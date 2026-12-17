#!/usr/bin/env python3
"""
Model-Agnostic Open-Weight LLM Adapter for Opportunity Radar.

Replaces proprietary CLI invocation in run_radar.sh with a transparent, $0.00-default
adapter executing the exact Stage 1 (6 workers) and optional Stage 2 prompts via:
  1. Local Ollama (`RADAR_LLM_PROVIDER=ollama`, configurable via `OLLAMA_MODELS` / `RADAR_LLM_MODEL`)
  2. Optional Free-Tier OpenAI-Compatible Endpoint (`RADAR_LLM_PROVIDER=openai_compat`)

Tracks per-call prompt/completion tokens, latency, schema-validation retries, and $0.00 runtime cost.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

STATE_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = STATE_DIR / "prompts"
WORK_DIR = STATE_DIR / "work"


class EligibilityFlagsSchema(BaseModel):
    undergrad: bool | None = None
    fresh_grad: bool | None = None
    requires_company: bool | None = None
    governorate: list[str] = Field(default_factory=list)
    is_online: bool | None = None
    is_free: bool | None = None
    source_tier: int | None = None
    track: str = "event"


class BriefSchema(BaseModel):
    organizer_profile: str = Field(..., min_length=3)
    what_and_goal: str = Field(..., min_length=3)
    agenda_and_flow: str = Field(..., min_length=3)
    recurrence_and_rarity: str = Field(..., min_length=2)
    effort_and_deliverables: str = Field(..., min_length=3)


class Stage1OpportunitySchema(BaseModel):
    title: str = Field(..., min_length=1)
    org: str = ""
    url: str = Field(..., min_length=4)
    deadline: str = "rolling"
    track: str = "1"
    track_fit: str = "general_or_idea"
    fit_score: int = Field(default=65, ge=0, le=100)
    location: str = "Online"
    eligibility_level: str = "✅ مؤهل بالكامل"
    eligibility_notes: str = ""
    team_requirement: str = "Individual or Team"
    stage_requirement: str = "Idea or Prototype"
    benefits: str = ""
    why_it_fits: str = ""
    eligibility_flags: EligibilityFlagsSchema = Field(default_factory=EligibilityFlagsSchema)
    brief: BriefSchema
    needs_review: bool = False
    ambiguity_reason: str = ""
    evidence_status: Literal["Verified", "Conditional", "UNVERIFIED_BLOCKED"] = "Verified"


class RejectedItemSchema(BaseModel):
    title: str = ""
    org: str = ""
    url: str = ""
    reason: str = ""
    recheck_after: str = ""


class Stage1WorkerOutput(BaseModel):
    opportunities: list[Stage1OpportunitySchema] = Field(default_factory=list)
    near_miss_today: list[dict[str, Any]] = Field(default_factory=list)
    rejected_today: list[RejectedItemSchema] = Field(default_factory=list)
    top_picks: list[dict[str, Any]] = Field(default_factory=list)
    sources_checked: list[str] = Field(default_factory=list)


class Stage2DecisionsOutput(BaseModel):
    merge_groups: list[dict[str, Any]] = Field(default_factory=list)
    adjudications: list[dict[str, Any]] = Field(default_factory=list)
    top_picks: list[dict[str, Any]] = Field(default_factory=list)
    editorial_note: str = ""


@dataclass
class AdapterConfig:
    provider: str = "ollama"
    model: str = "qwen2.5:7b"
    ollama_models: list[str] = None  # type: ignore[assignment]
    ollama_base_url: str = "http://127.0.0.1:11434"
    openai_base_url: str = ""
    openai_api_key: str = ""
    max_retries: int = 2
    timeout_sec: int = 60

    @classmethod
    def from_env(
        cls,
        provider_override: str | None = None,
        model_override: str | None = None,
    ) -> "AdapterConfig":
        provider = (provider_override or os.environ.get("RADAR_LLM_PROVIDER", "ollama")).strip().lower()
        raw_models = os.environ.get("OLLAMA_MODELS", "qwen2.5:7b,llama3.1:8b,mistral:7b")
        ollama_models = [m.strip() for m in raw_models.split(",") if m.strip()]
        default_model = ollama_models[0] if ollama_models else "qwen2.5:7b"
        model = (model_override or os.environ.get("RADAR_LLM_MODEL", default_model)).strip()
        try:
            max_retries = max(0, min(5, int(os.environ.get("RADAR_MAX_LLM_RETRIES", "2"))))
        except ValueError:
            max_retries = 2
        try:
            timeout_sec = max(5, min(300, int(os.environ.get("RADAR_LLM_TIMEOUT_SEC", "60"))))
        except ValueError:
            timeout_sec = 60
        return cls(
            provider=provider,
            model=model,
            ollama_models=ollama_models or [model],
            ollama_base_url=os.environ.get("RADAR_OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/"),
            openai_base_url=os.environ.get("RADAR_OPENAI_BASE_URL", "").rstrip("/"),
            openai_api_key=os.environ.get("RADAR_OPENAI_API_KEY", "").strip(),
            max_retries=max_retries,
            timeout_sec=timeout_sec,
        )


def _extract_json_object(raw_text: str) -> str:
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.S | re.I)
    if fence_match:
        return fence_match.group(1).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def estimate_live_llm_budget(
    *,
    total_candidates: int,
    eligible_candidates: int,
    avg_prompt_tokens: int = 1650,
    avg_completion_tokens: int = 950,
) -> dict[str, Any]:
    """Estimate live Ollama token/call budget when running full Stage 1 slices."""
    skipped = max(0, total_candidates - eligible_candidates)
    return {
        "total_candidates": total_candidates,
        "eligible_llm_items": eligible_candidates,
        "skipped_by_determinism": skipped,
        "estimated_prompt_tokens": eligible_candidates * avg_prompt_tokens,
        "estimated_completion_tokens": eligible_candidates * avg_completion_tokens,
        "estimated_cost_usd": 0.0,
        "note": "Projected local open-weight Ollama budget ($0.00 runtime cost); excludes items skipped by pre-step/dedup/403.",
    }


class OpenWeightAdapter:
    """Executes Stage 1 & Stage 2 prompts against Ollama or OpenAI-compatible free-tier endpoints."""

    def __init__(
        self,
        config: AdapterConfig | None = None,
        transport: Callable[[str, dict[str, Any], dict[str, str], int], dict[str, Any]] | None = None,
    ) -> None:
        self.config = config or AdapterConfig.from_env()
        self._transport = transport or self._default_post_json

    @staticmethod
    def _default_post_json(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        timeout_sec: int,
    ) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read(2_000_000).decode("utf-8", errors="replace")
        return json.loads(raw)

    def _call_model(self, system_prompt: str, user_prompt: str) -> tuple[str, int, int]:
        if self.config.provider == "ollama":
            url = f"{self.config.ollama_base_url}/api/chat"
            payload = {
                "model": self.config.model,
                "stream": False,
                "format": "json",
                "options": {"temperature": 0.1},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            data = self._transport(url, payload, {"Content-Type": "application/json"}, self.config.timeout_sec)
            content = str((data.get("message") or {}).get("content") or "")
            p_tok = int(data.get("prompt_eval_count") or 0)
            c_tok = int(data.get("eval_count") or 0)
            return content, p_tok, c_tok

        if self.config.provider == "openai_compat":
            if not self.config.openai_base_url:
                raise RuntimeError("RADAR_OPENAI_BASE_URL must be set when RADAR_LLM_PROVIDER=openai_compat.")
            url = f"{self.config.openai_base_url}/chat/completions"
            headers = {"Content-Type": "application/json"}
            if self.config.openai_api_key:
                headers["Authorization"] = f"Bearer {self.config.openai_api_key}"
            payload = {
                "model": self.config.model,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            data = self._transport(url, payload, headers, self.config.timeout_sec)
            choices = data.get("choices") or []
            content = str((choices[0].get("message") or {}).get("content") or "") if choices else ""
            usage = data.get("usage") or {}
            return content, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)

        raise RuntimeError(f"Unsupported RADAR_LLM_PROVIDER: {self.config.provider}")

    def run_validated(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        schema_cls: type[BaseModel],
    ) -> tuple[BaseModel, dict[str, Any]]:
        """Call configured LLM with bounded Pydantic retries and return (validated_model, metrics)."""
        t0 = time.perf_counter()
        retries_used = 0
        prompt_tokens = 0
        completion_tokens = 0
        last_err = ""

        for attempt in range(self.config.max_retries + 1):
            prompt = user_prompt
            if attempt > 0 and last_err:
                prompt += f"\n\nValidation error on previous response ({last_err}). Output strictly valid JSON matching the schema."
            raw_content, p_tok, c_tok = self._call_model(system_prompt, prompt)
            prompt_tokens += p_tok
            completion_tokens += c_tok
            try:
                validated = schema_cls.model_validate_json(_extract_json_object(raw_content))
                metrics = {
                    "provider": self.config.provider,
                    "model": self.config.model,
                    "calls_attempted": attempt + 1,
                    "schema_retries": retries_used,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "estimated_cost_usd": 0.0,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                }
                return validated, metrics
            except (ValidationError, json.JSONDecodeError) as exc:
                last_err = str(exc)[:220]
                if attempt < self.config.max_retries:
                    retries_used += 1
                    continue
                raise RuntimeError(f"LLM output failed schema validation after {retries_used} retries: {last_err}") from exc

        raise RuntimeError("Unreachable retry loop exit")


def _load_profile_json() -> dict[str, Any]:
    for p in (STATE_DIR / "profile.json", STATE_DIR / "profile.example.json"):
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return {"owner": {"academic_status": "undergrad", "has_registered_company": False}}


def cmd_stage1(worker_name: str, adapter: OpenWeightAdapter) -> int:
    base_prompt = (PROMPTS_DIR / "_stage1_base.txt").read_text(encoding="utf-8")
    worker_prompt = (PROMPTS_DIR / "workers" / f"{worker_name}.txt").read_text(encoding="utf-8")
    slice_path = WORK_DIR / f"slice_{worker_name}.json"
    if not slice_path.exists():
        print(f"[error] Missing slice file: {slice_path}", file=sys.stderr)
        return 1

    slice_data = json.loads(slice_path.read_text(encoding="utf-8"))
    profile_data = _load_profile_json()

    system_prompt = f"{base_prompt}\n\n{worker_prompt}\n\nRespond ONLY with valid JSON."
    user_prompt = (
        "=== PROFILE JSON ===\n"
        + json.dumps(profile_data, ensure_ascii=False)
        + "\n\n=== WORKER SLICE JSON ===\n"
        + json.dumps(slice_data, ensure_ascii=False)
    )

    validated, metrics = adapter.run_validated(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema_cls=Stage1WorkerOutput,
    )
    out_file = WORK_DIR / f"worker_{worker_name}.json"
    metrics_file = WORK_DIR / f"llm_metrics_{worker_name}.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(validated.model_dump_json(indent=2), encoding="utf-8")
    metrics_file.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"[ok] stage1 worker={worker_name} model={metrics['model']} tokens={metrics['prompt_tokens']}+{metrics['completion_tokens']} retries={metrics['schema_retries']} cost=$0.00")
    return 0


def cmd_stage2(adapter: OpenWeightAdapter) -> int:
    s2_prompt = (PROMPTS_DIR / "stage2_synthesizer.txt").read_text(encoding="utf-8")
    s2_in_path = WORK_DIR / "stage2_input.json"
    if not s2_in_path.exists():
        print(f"[error] Missing stage2_input.json: {s2_in_path}", file=sys.stderr)
        return 1

    s2_in = json.loads(s2_in_path.read_text(encoding="utf-8"))
    profile_data = _load_profile_json()
    user_prompt = (
        "=== PROFILE JSON ===\n"
        + json.dumps(profile_data, ensure_ascii=False)
        + "\n\n=== STAGE 2 INPUT JSON ===\n"
        + json.dumps(s2_in, ensure_ascii=False)
    )
    validated, metrics = adapter.run_validated(
        system_prompt=f"{s2_prompt}\n\nRespond ONLY with valid JSON.",
        user_prompt=user_prompt,
        schema_cls=Stage2DecisionsOutput,
    )
    out_file = WORK_DIR / "stage2_decisions.json"
    metrics_file = WORK_DIR / "llm_metrics_stage2.json"
    out_file.write_text(validated.model_dump_json(indent=2), encoding="utf-8")
    metrics_file.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"[ok] stage2 model={metrics['model']} tokens={metrics['prompt_tokens']}+{metrics['completion_tokens']} cost=$0.00")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open-weight LLM adapter for Opportunity Radar workers")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("stage1", help="Run a single Stage 1 worker prompt against its slice")
    p1.add_argument("--worker", required=True)
    p1.add_argument("--provider", default=None)
    p1.add_argument("--model", default=None)

    p2 = sub.add_parser("stage2", help="Run optional Stage 2 synthesizer")
    p2.add_argument("--provider", default=None)
    p2.add_argument("--model", default=None)

    args = parser.parse_args(argv)
    cfg = AdapterConfig.from_env(provider_override=args.provider, model_override=args.model)
    adapter = OpenWeightAdapter(config=cfg)
    try:
        if args.cmd == "stage1":
            return cmd_stage1(args.worker, adapter)
        return cmd_stage2(adapter)
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
