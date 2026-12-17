"""Tests for HTTP 403/timeout degradation, bounded schema retries, and frugality tracking."""

import json
from pathlib import Path
from typing import Any

from src.llm_provider import (
    FrugalityTracker,
    FrugalLLMProvider,
    ProviderConfig,
    estimate_live_llm_budget,
)
from src.pipeline import run_pipeline


def test_http_403_and_timeout_degrade_gracefully_without_fabrication(tmp_path: Path) -> None:
    dataset = {
        "opportunities": [
            {
                "title": "Blocked Hackathon",
                "organizer": "Protected Host",
                "url": "https://blocked.example.devpost.com/2026",
                "source": "Directory",
                "track": "hackathon",
                "deadline": "2027-02-10",
                "prize_text": "$15,000",
                "undergrad_eligible": True,
                "simulated_http_status": 403,
                "simulated_error": "HTTP 403 Forbidden / Anti-Bot Protection",
            },
            {
                "title": "Timed Out Portal",
                "organizer": "Slow Host",
                "url": "https://slow.example.org/expo",
                "source": "Feed",
                "track": "event",
                "deadline": "2027-02-01",
                "simulated_error": "Request timed out after 8s",
            },
        ]
    }
    in_path = tmp_path / "blocked.json"
    in_path.write_text(json.dumps(dataset), encoding="utf-8")

    report = run_pipeline(input_path=in_path, demo_mode=True)
    assert len(report.opportunities) == 2
    assert report.business_value.unverified_blocked_flagged == 2

    for opp in report.opportunities:
        assert opp.evidence_status == "UNVERIFIED_BLOCKED"
        assert opp.deadline == "unverified"
        assert opp.deadline_status == "unverified"
        assert opp.prize.has_cash_prize is False
        assert opp.prize.prize_type == "unknown"
        assert opp.eligibility.undergrad_eligible is None
        assert any("verify manually" in flag.lower() for flag in opp.devils_advocate)


def test_llm_provider_retries_on_invalid_json_and_tracks_frugality() -> None:
    attempts: list[int] = []

    def mock_transport(url: str, payload: dict[str, Any], headers: dict[str, str], timeout_sec: int) -> dict[str, Any]:
        attempts.append(1)
        if len(attempts) == 1:
            # Invalid JSON on first attempt -> should trigger bounded retry
            return {
                "message": {"content": '{"brief": {"organizer_legitimacy": "short"}}'},
                "prompt_eval_count": 100,
                "eval_count": 20,
            }
        valid_payload = {
            "brief": {
                "organizer_legitimacy": "Verified university coalition.",
                "actual_offering": "€12,000 cash prize for student AI prototypes.",
                "format_commitment": "Hybrid Paris + Online, 48 hours.",
                "recurrence_scarcity": "Annual event.",
                "effort_vs_roi": "Medium weekend effort with strong cash upside.",
            },
            "why_it_fits": "Strong fit for student AI team building an MVP.",
            "devils_advocate_flags": ["Requires working prototype within 48 hours."],
        }
        return {
            "message": {"content": json.dumps(valid_payload)},
            "prompt_eval_count": 120,
            "eval_count": 85,
        }

    cfg = ProviderConfig(provider="ollama", model="qwen2.5:7b", max_retries=2)
    provider = FrugalLLMProvider(config=cfg, transport=mock_transport)
    tracker = FrugalityTracker(provider="ollama", model="qwen2.5:7b")

    res = provider.enrich_opportunity(context_payload={"title": "Test"}, tracker=tracker)
    assert res is not None
    assert len(attempts) == 2

    metrics = tracker.snapshot()
    assert metrics.llm_calls_attempted == 1
    assert metrics.llm_calls_succeeded == 1
    assert metrics.schema_validation_retries == 1
    assert metrics.prompt_tokens == 220
    assert metrics.completion_tokens == 105
    assert metrics.estimated_cost_usd == 0.0


def test_projected_live_llm_budget_helper() -> None:
    budget = estimate_live_llm_budget(raw_scanned=22, eligible_items_for_llm=14)
    assert budget.eligible_items_for_llm == 14
    assert budget.skipped_items_by_determinism == 8
    assert budget.projected_prompt_tokens == 14 * 480
    assert budget.projected_completion_tokens == 14 * 220
    assert budget.projected_cost_usd == 0.0
