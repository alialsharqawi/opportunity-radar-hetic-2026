"""Tests for HTTP 403/timeout graceful degradation, deadline parsing, and personal_filter in radar_helper.py."""

import io
import urllib.error
from datetime import date
from unittest.mock import patch

import radar_helper as rh


def test_http_403_degrades_gracefully_without_silent_empty_string() -> None:
    err = urllib.error.HTTPError(
        url="https://blocked.example.devpost.com/2026",
        code=403,
        msg="Forbidden",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(b"Access Denied"),
    )
    with patch("urllib.request.urlopen", side_effect=err):
        link_res = rh.check_opportunity_link({"url": "https://blocked.example.devpost.com/2026"})
        pref_res = rh.prefetch_candidate_page_status("https://blocked.example.devpost.com/2026")

    assert link_res["ok"] is False
    assert link_res["http_status"] == 403
    assert link_res["blocked"] is True
    assert "403" in link_res["block_reason"]

    assert pref_res["ok"] is False
    assert pref_res["http_status"] == 403
    assert pref_res["blocked"] is True
    assert pref_res["excerpt"] == ""
    assert "403" in pref_res["block_reason"]


def test_timeout_degrades_gracefully_as_blocked() -> None:
    with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
        pref_res = rh.prefetch_candidate_page_status("https://slow.example.org/portal", timeout=3)
    assert pref_res["ok"] is False
    assert pref_res["blocked"] is True
    assert "timed out" in pref_res["block_reason"].lower()


def test_parse_iso_date_and_personal_filter_blockers() -> None:
    assert rh.parse_iso_date("2027-01-18") == date(2027, 1, 18)
    assert rh.parse_iso_date("rolling") is None

    prof = {"owner": {"academic_status": "undergrad", "has_registered_company": False}}
    bucket_co, tag_co = rh.personal_filter(
        {"fit_score": 85, "eligibility_flags": {"requires_company": True, "undergrad": True}},
        profile=prof,
    )
    assert bucket_co == "near_miss"
    assert tag_co

    bucket_ok, _ = rh.personal_filter(
        {"fit_score": 85, "eligibility_flags": {"requires_company": False, "undergrad": True, "is_free": True}},
        profile=prof,
    )
    assert bucket_ok == "direct"
