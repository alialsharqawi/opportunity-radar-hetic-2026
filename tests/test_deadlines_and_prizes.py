"""Tests for deadline/timezone parsing and cash vs. non-cash / $0 prize classification."""

from datetime import datetime
from zoneinfo import ZoneInfo

from src.deterministic import extract_prize_info, parse_deadline_info


def test_deadline_timezone_crossing_midnight() -> None:
    # 2026-12-17T23:30:00Z is 2026-12-18 00:30 in Europe/Paris (UTC+1)
    ref = datetime(2026, 12, 17, 23, 30, tzinfo=ZoneInfo("UTC"))
    norm_dl, status, days_left = parse_deadline_info(
        "2026-12-18T22:59:00Z", tz_name="Europe/Paris", reference_now=ref
    )
    assert norm_dl == "2026-12-18"
    assert status == "closing_today"
    assert days_left == 0


def test_deadline_expired_urgent_upcoming_and_rolling() -> None:
    ref = datetime(2026, 12, 17, 12, 0, tzinfo=ZoneInfo("Europe/Paris"))

    assert parse_deadline_info("2026-12-10", tz_name="Europe/Paris", reference_now=ref) == (
        "2026-12-10",
        "expired",
        -7,
    )
    assert parse_deadline_info("2026-12-21", tz_name="Europe/Paris", reference_now=ref) == (
        "2026-12-21",
        "urgent",
        4,
    )
    assert parse_deadline_info("2027-01-15", tz_name="Europe/Paris", reference_now=ref) == (
        "2027-01-15",
        "upcoming",
        29,
    )
    assert parse_deadline_info("rolling", tz_name="Europe/Paris", reference_now=ref) == (
        "rolling",
        "rolling",
        None,
    )


def test_prize_extraction_distinguishes_cash_credits_and_zero_value() -> None:
    cash = extract_prize_info("€12,000 Cash Prize + Cloud Credits")
    assert cash.has_cash_prize is True
    assert cash.prize_type == "cash"
    assert "€12,000" in cash.cash_amount_display

    zero = extract_prize_info("$0 (Digital badges & certificates only)")
    assert zero.has_cash_prize is False
    assert zero.prize_type == "zero_value"

    credits = extract_prize_info("$5,000 Cloud & API Credits")
    assert credits.has_cash_prize is False
    assert credits.prize_type == "credits"

    non_cash = extract_prize_info("Mentorship & Peer Review (Non-cash)")
    assert non_cash.has_cash_prize is False
    assert non_cash.prize_type == "non_cash"
