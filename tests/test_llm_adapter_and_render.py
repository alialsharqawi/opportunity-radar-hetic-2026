"""Tests for llm_adapter.py schema retries, budget projection, real snapshot render, and PII safety."""

import json
import re
from pathlib import Path
from typing import Any

import llm_adapter as la
import radar_render as rr

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_LEAKS = [
    re.compile(r'(?:^|[\s"\'=])/home/[a-zA-Z0-9._-]+/'),
    re.compile(r"\bcyborg\b", re.I),
    re.compile(r"tahseel|تحصيل", re.I),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z]{20,}"),
    re.compile(r"ghp_[0-9A-Za-z]{20,}"),
    re.compile(r"gho_[0-9A-Za-z]{20,}"),
    re.compile(r"(?<!\d)(?:\+20|0020|01[0125]\d{8})(?!\d)"),
    re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"),
    re.compile(r"wa\.me/|api\.whatsapp\.com", re.I),
    re.compile(r"[\u0660-\u0669]{10,12}"),
    re.compile(r"@(?:gmail|yahoo|outlook|hotmail)\.com", re.I),
]


def test_llm_adapter_retries_invalid_json_and_tracks_metrics() -> None:
    calls: list[int] = []

    def mock_transport(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            return {"message": {"content": "{bad json"}, "prompt_eval_count": 50, "eval_count": 10}
        valid = {
            "opportunities": [
                {
                    "title": "Test Hackathon",
                    "org": "OpenOrg",
                    "url": "https://example.org/hack",
                    "deadline": "2027-02-01",
                    "fit_score": 82,
                    "brief": {
                        "organizer_profile": "Verified university org",
                        "what_and_goal": "AI prototype challenge",
                        "agenda_and_flow": "Online 48h build",
                        "recurrence_and_rarity": "Annual",
                        "effort_and_deliverables": "Repo + 3m video",
                    },
                }
            ],
            "rejected_today": [],
            "sources_checked": ["Devpost API"],
        }
        return {
            "message": {"content": json.dumps(valid)},
            "prompt_eval_count": 400,
            "eval_count": 150,
        }

    cfg = la.AdapterConfig(provider="ollama", model="qwen2.5:7b", max_retries=2)
    adapter = la.OpenWeightAdapter(config=cfg, transport=mock_transport)
    out, metrics = adapter.run_validated(
        system_prompt="sys",
        user_prompt="usr",
        schema_cls=la.Stage1WorkerOutput,
    )
    assert len(calls) == 2
    assert len(out.opportunities) == 1  # type: ignore[attr-defined]
    assert metrics["schema_retries"] == 1
    assert metrics["prompt_tokens"] == 450
    assert metrics["completion_tokens"] == 160
    assert metrics["estimated_cost_usd"] == 0.0


def test_estimate_live_llm_budget() -> None:
    est = la.estimate_live_llm_budget(total_candidates=200, eligible_candidates=120)
    assert est["skipped_by_determinism"] == 80
    assert est["estimated_cost_usd"] == 0.0


def test_real_snapshot_renders_and_passes_strict_pii_scan() -> None:
    enr_path = REPO_ROOT / "data" / "snapshot_enriched.json"
    dig_path = REPO_ROOT / "data" / "snapshot_digest.json"
    enr = json.loads(enr_path.read_text(encoding="utf-8"))
    dig = json.loads(dig_path.read_text(encoding="utf-8"))

    html_out = rr.render_html_report(enriched=enr, digest=dig)
    assert '<html lang="en" dir="ltr">' in html_out
    assert "🌐 EN / AR" in html_out
    assert "Override Score" in html_out
    assert "Export decisions.json" in html_out
    assert "Why You Might Skip" in html_out
    assert "Blocked · Manual Check" in html_out
    assert "Full Accumulated Sweep:" in html_out
    assert "Tiered Time-Saved (Assumed):" in html_out

    # Urgent KPI box and Closing Soon banner count must always match dynamically
    kpi_urgent = re.search(r'<div class="kpi-num">(\d+) ⏰</div>', html_out)
    banner_urgent = re.search(r'Closing Soon — Opportunities Closing Within 7 Days \((\d+)\)', html_out)
    assert kpi_urgent and banner_urgent
    assert kpi_urgent.group(1) == banner_urgent.group(1)

    # EN-mode badges must translate and Arabic prose must have isolated dir="rtl"
    assert '<span class="badge badge-new" data-en="New Today 🔥"' in html_out
    assert 'dir="rtl" lang="ar"' in html_out

    for pat in FORBIDDEN_LEAKS:
        assert not pat.search(enr_path.read_text(encoding="utf-8")), f"Leak {pat.pattern} in snapshot_enriched.json"
        assert not pat.search(dig_path.read_text(encoding="utf-8")), f"Leak {pat.pattern} in snapshot_digest.json"
        assert not pat.search(html_out), f"Leak {pat.pattern} in rendered HTML"
