"""CLI entrypoint for Opportunity Radar (demo offline mode & live local Ollama mode)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.llm_provider import ProviderConfig
from src.pipeline import run_pipeline
from src.report_renderer import render_html_report

REPO_ROOT = Path(__file__).resolve().parent.parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opportunity-radar",
        description="Frugal, deterministic-first opportunity radar for founders and student teams.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run completely offline against bundled sanitized demo data (zero API keys, zero network).",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Path to input JSON file (defaults to data/demo_opportunities.json in --demo mode).",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        default=None,
        help="Path to founder profile YAML (defaults to config/personas/student_startup_team.yaml in --demo mode).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output HTML report path (defaults to dist/demo_report.html in --demo mode, else dist/report.html).",
    )
    parser.add_argument(
        "--json-output",
        type=Path,
        default=None,
        help="Optional path to also write the structured PipelineReport JSON.",
    )
    parser.add_argument(
        "--provider",
        choices=["demo", "ollama", "openai_compat"],
        default=None,
        help="Override RADAR_LLM_PROVIDER (defaults to ollama, or demo when --demo is set).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Override RADAR_LLM_MODEL (e.g., qwen2.5:7b, llama3.1, mistral).",
    )
    parser.add_argument(
        "--timezone",
        default=None,
        help="Override profile timezone (e.g., Europe/Paris, Africa/Cairo, UTC).",
    )
    parser.add_argument(
        "--review-minutes",
        type=float,
        default=None,
        help="Assumed manual review minutes per listing for time-saved estimation (default: 4.0).",
    )
    parser.add_argument(
        "--fetch-live",
        action="store_true",
        help="Perform live HTTP checks on non-demo URLs (disabled in --demo mode).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    input_path = args.input or (REPO_ROOT / "data" / "demo_opportunities.json")
    if args.profile is not None:
        profile_path = args.profile
    elif args.demo:
        profile_path = REPO_ROOT / "config" / "personas" / "student_startup_team.yaml"
    else:
        ex = REPO_ROOT / "config" / "founder_profile.example.yaml"
        profile_path = ex if ex.exists() else None

    if args.output is not None:
        output_html = args.output
    elif args.demo:
        output_html = REPO_ROOT / "dist" / "demo_report.html"
    else:
        output_html = REPO_ROOT / "dist" / "report.html"

    json_output = args.json_output or output_html.with_suffix(".json")

    if not input_path.exists():
        print(f"[error] Input dataset not found: {input_path}", file=sys.stderr)
        return 1

    provider_cfg = ProviderConfig.from_env(
        provider_override="demo" if args.demo else args.provider,
        model_override=args.model,
    )

    report = run_pipeline(
        input_path=input_path,
        profile_path=profile_path,
        provider_config=provider_cfg,
        demo_mode=args.demo,
        fetch_live=False if args.demo else args.fetch_live,
        timezone_override=args.timezone,
        review_minutes_override=args.review_minutes,
    )

    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(render_html_report(report), encoding="utf-8")
    json_output.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    bv = report.business_value
    fg = report.frugality
    pb = fg.projected_live_budget
    print(
        f"[ok] Report generated: {output_html}\n"
        f"     JSON audit:       {json_output}\n"
        f"     Scanned={bv.raw_scanned} | DuplicatesCollapsed={bv.duplicates_collapsed} | "
        f"Filtered={bv.expired_or_excluded_filtered} | "
        f"Actionable={bv.actionable_cards} ({bv.ready_or_conditional_cards} ready/conditional + "
        f"{bv.unverified_blocked_flagged} UNVERIFIED_BLOCKED for manual check)\n"
        f"     Est. Time Saved:  ~{bv.estimated_minutes_saved:g} min ({bv.time_saved_pct:g}%) | {bv.formula_description}\n"
        f"     Scaled 100/wk:    Before {bv.scaled_100_manual_minutes:g}m -> After {bv.scaled_100_assisted_minutes:g}m "
        f"= ~{bv.scaled_100_saved_minutes:g}m saved (assumed)\n"
        f"     Frugality:        provider={fg.provider} model={fg.model} cost=${fg.estimated_cost_usd:.2f} "
        f"det_steps={fg.deterministic_steps} llm_attempted={fg.llm_calls_attempted} "
        f"llm_skipped={fg.llm_calls_skipped_by_determinism} retries={fg.schema_validation_retries}\n"
        f"     Proj. Live LLM:   {pb.eligible_items_for_llm}/{bv.raw_scanned} eligible calls "
        f"(~{pb.projected_prompt_tokens} prompt + ~{pb.projected_completion_tokens} completion tokens, ${pb.projected_cost_usd:.2f} local Ollama)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
