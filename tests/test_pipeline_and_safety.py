"""End-to-end demo pipeline tests and PII/secret safety checks on bundled files."""

import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.pipeline import run_pipeline
from src.report_renderer import render_html_report

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_LEAK_PATTERNS = [
    re.compile(r"/home/[a-zA-Z0-9._-]+/"),
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"sk-[0-9A-Za-z]{20,}"),
    re.compile(r"ghp_[0-9A-Za-z]{20,}"),
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),  # Telegram bot token pattern
]


def test_end_to_end_demo_pipeline_and_html_report() -> None:
    ref = datetime(2026, 12, 17, 15, 0, tzinfo=ZoneInfo("Europe/Paris"))
    report = run_pipeline(
        input_path=REPO_ROOT / "data" / "demo_opportunities.json",
        profile_path=REPO_ROOT / "config" / "personas" / "student_startup_team.yaml",
        demo_mode=True,
        reference_now=ref,
    )

    # Demo dataset has 22 items: 1 duplicate collapsed, 1 expired filtered, 1 spam excluded -> 19 actionable (17 ready/conditional + 2 blocked)
    assert report.demo_mode is True
    assert report.frugality.estimated_cost_usd == 0.0
    assert report.frugality.llm_calls_attempted == 0
    assert report.business_value.raw_scanned == 22
    assert report.business_value.duplicates_collapsed == 1
    assert report.business_value.expired_or_excluded_filtered == 2
    assert report.business_value.ready_or_conditional_cards == 17
    assert report.business_value.unverified_blocked_flagged == 2
    assert report.business_value.actionable_cards == 19
    assert report.business_value.manual_baseline_minutes == 88.0
    assert report.business_value.agent_assisted_human_minutes == 22.0
    assert report.business_value.estimated_minutes_saved == 66.0
    assert report.business_value.scaled_100_saved_minutes > 0
    assert report.frugality.projected_live_budget.eligible_items_for_llm <= 17
    assert report.frugality.projected_live_budget.projected_cost_usd == 0.0

    html_out = render_html_report(report)
    assert '<html lang="en" dir="ltr">' in html_out
    assert "EN / AR" in html_out
    assert "Devil's Advocate" in html_out
    assert "Deep Event Brief" in html_out
    assert "Export decisions.json" in html_out
    assert "Override Score" in html_out
    assert "Blocked - Manual Check Required" in html_out
    assert "$0 Non-Cash" in html_out
    assert "17 ready/conditional + 2 UNVERIFIED_BLOCKED" in html_out
    assert "Before vs. After Time-Saved Formula" in html_out


def test_demo_data_and_configs_contain_no_secrets_or_private_paths() -> None:
    targets = [
        REPO_ROOT / "data" / "demo_opportunities.json",
        REPO_ROOT / "config" / "founder_profile.example.yaml",
        REPO_ROOT / "config" / "personas" / "solo_ai_saas.yaml",
        REPO_ROOT / "config" / "personas" / "student_startup_team.yaml",
        REPO_ROOT / ".env.example",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for pat in FORBIDDEN_LEAK_PATTERNS:
            assert not pat.search(text), f"Sensitive pattern {pat.pattern} found in {path}"
