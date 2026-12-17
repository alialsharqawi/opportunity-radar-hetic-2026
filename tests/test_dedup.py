"""Tests for URL canonicalization and near-duplicate collapsing."""

from src.deterministic import canonicalize_url, deduplicate_opportunities, is_near_duplicate
from src.schemas import RawOpportunity


def test_canonicalize_url_strips_tracking_and_www() -> None:
    raw = "https://www.example.org/events/ai-hack/?utm_source=x&fbclid=123&ref=abc#top"
    assert canonicalize_url(raw) == "https://example.org/events/ai-hack"


def test_near_duplicate_pair_collapses_with_merged_signals() -> None:
    a = RawOpportunity(
        title="AI Agent Builders Summit & Hackathon 2026",
        organizer="AgentCraft Collective",
        url="https://example.org/agentcraft-summit-2026?utm_medium=social",
        source="Aggregator RSS",
        deadline="2027-01-25",
        prize_text="$8,000 Cash Prize",
        snippet="Global online challenge for autonomous multi-agent workflows.",
        source_excerpt="Solo or teams up to 4. Free registration.",
        undergrad_eligible=True,
    )
    b = RawOpportunity(
        title="AI Agent Builders Summit Hackathon — Global Edition",
        organizer="AgentCraft Collective",
        url="https://events.example.org/agentcraft-global-2026",
        source="Community Digest",
        deadline="2027-01-25",
        snippet="Build reliable AI agents.",
    )
    assert is_near_duplicate(a, b) is True
    kept, meta = deduplicate_opportunities([a, b])
    assert len(kept) == 1
    assert set(meta[0]["sources"]) == {"Aggregator RSS", "Community Digest"}
    assert meta[0]["merged_titles"] == ["AI Agent Builders Summit Hackathon — Global Edition"]
    assert kept[0].undergrad_eligible is True


def test_distinct_events_same_organizer_do_not_collapse() -> None:
    a = RawOpportunity(
        title="Paris FinTech Hackathon 2027",
        organizer="EuroTech",
        url="https://example.org/fintech-hack",
        deadline="2027-01-20",
    )
    b = RawOpportunity(
        title="Paris Climate Hardware Fellowship 2027",
        organizer="EuroTech",
        url="https://example.org/climate-fellowship",
        deadline="2027-03-10",
    )
    assert is_near_duplicate(a, b) is False
    kept, _ = deduplicate_opportunities([a, b])
    assert len(kept) == 2
