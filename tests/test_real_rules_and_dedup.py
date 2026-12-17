"""Tests for the real ported radar_rules.py and radar_helper.py deduplication logic."""

from datetime import date

import radar_helper as rh
import radar_rules as rr


def test_real_rules_engine_loads_and_filters_spam_vs_hackathons() -> None:
    rules = rr.get_rules("tech")
    assert rules.has_accept_signal("Global AI Agents Hackathon 2026") is True
    assert rules.is_spam("Forex Day Trading Signals Bootcamp") is True
    assert rules.is_link_noise("https://facebook.com/somepage") is True


def test_canonicalize_url_strips_tracking_and_ticket_params() -> None:
    raw = "https://www.example.org/events/hack/?utm_source=x&fbclid=123&ticket=abc&ref=rss"
    assert rh.canonicalize_url(raw) == "https://example.org/events/hack"


def test_near_duplicate_events_collapse_in_real_helper() -> None:
    today = date(2026, 12, 17)
    a = {
        "title": "Global AI Agents Hackathon 2026",
        "org": "AgentCraft Collective",
        "url": "https://example.org/agentcraft-2026?utm_source=rss",
        "source": "Devpost API",
        "deadline": "2027-01-25",
        "benefits": "$8,000 cash prize",
        "why_it_fits": "Great AI agent track",
        "brief": {
            "organizer_profile": "AgentCraft",
            "what_and_goal": "Build AI agents",
            "agenda_and_flow": "Online 48h",
            "recurrence_and_rarity": "Annual",
            "effort_and_deliverables": "GitHub repo + demo",
        },
        "eligibility_flags": {
            "undergrad": True,
            "fresh_grad": True,
            "requires_company": False,
            "governorate": ["online"],
            "is_online": True,
            "is_free": True,
            "source_tier": 1,
            "track": "hackathon",
        },
    }
    b = {
        "title": "Global AI Agents Hackathon — Global Edition 2026",
        "org": "AgentCraft Collective",
        "url": "https://events.example.org/agentcraft-global",
        "source": "Community Feed",
        "deadline": "2027-01-25",
    }
    deduped = rh._dedup_incoming_by_canonical_url([a, b], today)
    assert len(deduped) == 1
    assert set(deduped[0]["sources"]) == {"Devpost API", "Community Feed"}
    assert deduped[0]["merged_duplicate_titles"] == ["Global AI Agents Hackathon — Global Edition 2026"]


def test_bilingual_gdg_aast_parenthetical_duplicate_collapses() -> None:
    today = date(2026, 12, 17)
    a = {
        "title": "Cloud Computing Kickoff: Demystifying the Cloud",
        "org": "GDG on Campus — الأكاديمية العربية للعلوم والتكنولوجيا (AAST أبو قير)",
        "url": "https://gdg.community.dev/events/details/google-gdg-on-campus-aast-presents-cloud-computing-kickoff/",
        "source": "GDG Egypt Live API",
        "deadline": "2026-12-17",
        "benefits": "Hands-on cloud workshop",
        "why_it_fits": "Good cloud fundamentals",
    }
    b = {
        "title": "Cloud Computing Kickoff: Demystifying the Cloud (GDG on Campus AAST Abu Qir)",
        "org": "GDG on Campus AAST Abu Qir",
        "url": "https://gdg.community.dev/e/mmyu72/",
        "source": "GDG Egypt Live API",
        "deadline": "2026-12-17",
    }
    deduped = rh._dedup_incoming_by_canonical_url([a, b], today)
    assert len(deduped) == 1
    assert "merged_duplicate_titles" in deduped[0]
    assert "Cloud Computing Kickoff: Demystifying the Cloud (GDG on Campus AAST Abu Qir)" in deduped[0]["merged_duplicate_titles"]
