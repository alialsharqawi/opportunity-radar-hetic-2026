"""Pydantic v2 schemas for Opportunity Radar pipeline, validation, and frugality tracking."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

EvidenceStatus = Literal["Verified", "Conditional", "UNVERIFIED_BLOCKED"]
TrackType = Literal["hackathon", "incubator", "accelerator", "grant", "competition", "event"]
PrizeType = Literal["cash", "credits", "non_cash", "zero_value", "unknown"]
DeadlineStatus = Literal["closing_today", "urgent", "upcoming", "rolling", "expired", "unverified"]


class FounderDetails(BaseModel):
    """Founder eligibility constraints used by deterministic hard-filter rules."""

    academic_status: Literal["student", "recent_grad", "founder"] = "student"
    has_registered_company: bool = False
    team_size: int = Field(default=2, ge=1, le=20)
    preferred_locations: list[str] = Field(default_factory=lambda: ["Paris", "Europe", "Online"])
    target_tracks: list[str] = Field(
        default_factory=lambda: ["hackathon", "incubator", "grant", "accelerator", "competition"]
    )
    allow_invite_only: bool = False
    require_free_entry: bool = True


class FounderInterests(BaseModel):
    """Keyword preferences for deterministic relevance scoring."""

    boost_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)


class FounderAssumptions(BaseModel):
    """Transparent assumptions for business-value time-saved calculation."""

    review_minutes_per_listing: float = Field(default=4.0, ge=0.5, le=60.0)


class FounderProfile(BaseModel):
    """Top-level profile loaded from YAML config."""

    profile_name: str = "Generic Early-Stage Founder Profile"
    timezone: str = "Europe/Paris"
    founder: FounderDetails = Field(default_factory=FounderDetails)
    interests: FounderInterests = Field(default_factory=FounderInterests)
    assumptions: FounderAssumptions = Field(default_factory=FounderAssumptions)


class RawOpportunity(BaseModel):
    """Raw incoming opportunity record from a collector, API, feed, or demo snapshot."""

    id: str | None = None
    title: str
    organizer: str = ""
    url: str
    source: str = "unknown"
    track: str = "hackathon"
    location: str = "Online"
    deadline: str | None = None
    prize_text: str = ""
    snippet: str = ""
    source_excerpt: str = ""
    undergrad_eligible: bool | None = None
    requires_company: bool | None = None
    is_online: bool | None = None
    is_free: bool | None = None
    invite_only: bool = False
    min_team_size: int | None = None
    max_team_size: int | None = None
    stage_requirement: str = "Idea or Prototype"
    recurrence: str = "Annual"
    simulated_http_status: int | None = None
    simulated_error: str | None = None
    is_synthetic: bool = True


class PrizeInfo(BaseModel):
    """Deterministic prize classification distinguishing cash vs. credits vs. non-cash vs. $0."""

    has_cash_prize: bool = False
    cash_amount_display: str = ""
    cash_amount_usd_est: float = 0.0
    prize_type: PrizeType = "unknown"
    raw_prize_text: str = ""


class EligibilityFlags(BaseModel):
    """Structured eligibility metadata evaluated deterministically before rendering."""

    undergrad_eligible: bool | None = None
    requires_company: bool | None = None
    is_online: bool | None = None
    is_free: bool | None = None
    invite_only: bool = False
    team_requirement: str = "Individual or Team"
    stage_requirement: str = "Idea or Prototype"


class Brief5Q(BaseModel):
    """Five decisive founder questions for rapid critical evaluation."""

    organizer_legitimacy: str = Field(..., min_length=8)
    actual_offering: str = Field(..., min_length=8)
    format_commitment: str = Field(..., min_length=8)
    recurrence_scarcity: str = Field(..., min_length=4)
    effort_vs_roi: str = Field(..., min_length=8)


class LLMCardEnrichment(BaseModel):
    """Strict schema enforced on optional LLM responses (with bounded retries)."""

    brief: Brief5Q
    why_it_fits: str = Field(..., min_length=10)
    devils_advocate_flags: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("devils_advocate_flags", mode="before")
    @classmethod
    def _clean_flags(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(v).strip() for v in value if str(v).strip()][:5]


class FetchResult(BaseModel):
    """Outcome of HTTP link inspection with explicit graceful degradation."""

    ok: bool
    http_status: int | None = None
    blocked: bool = False
    block_reason: str = ""
    excerpt: str = ""


class EvaluatedOpportunity(BaseModel):
    """Fully processed opportunity ready for HTML report rendering and decision export."""

    id: str
    title: str
    organizer: str
    url: str
    canonical_url: str
    sources: list[str]
    merged_duplicate_titles: list[str] = Field(default_factory=list)
    track: str
    location: str
    deadline: str
    deadline_status: DeadlineStatus
    days_left: int | None = None
    evidence_status: EvidenceStatus
    evidence_reason: str = ""
    http_status: int | None = None
    source_excerpt: str = ""
    prize: PrizeInfo
    eligibility: EligibilityFlags
    blocker_reasons: list[str] = Field(default_factory=list)
    fit_score: int = Field(ge=0, le=100)
    score_breakdown: list[str] = Field(default_factory=list)
    why_it_fits: str
    devils_advocate: list[str] = Field(default_factory=list)
    brief: Brief5Q
    is_synthetic: bool = True
    enrichment_mode: Literal["deterministic", "llm_validated", "blocked_unverified"] = "deterministic"


class FilteredRecord(BaseModel):
    """Record filtered out deterministically (expired or excluded) for audit transparency."""

    title: str
    organizer: str
    url: str
    reason: str


class ProjectedLLMBudget(BaseModel):
    """Projected token and call budget when running live against local Ollama (clearly labeled estimate)."""

    eligible_items_for_llm: int = 0
    skipped_items_by_determinism: int = 0
    assumed_prompt_tokens_per_call: int = 480
    assumed_completion_tokens_per_call: int = 220
    projected_prompt_tokens: int = 0
    projected_completion_tokens: int = 0
    projected_cost_usd: float = 0.0
    note: str = "Estimated live open-weight Ollama budget (assumed ~480 prompt + ~220 completion tokens/call)."


class FrugalityMetrics(BaseModel):
    """Per-run operational frugality and cost telemetry."""

    provider: str
    model: str
    deterministic_steps: int = 0
    llm_calls_attempted: int = 0
    llm_calls_succeeded: int = 0
    llm_calls_skipped_by_determinism: int = 0
    schema_validation_retries: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    projected_live_budget: ProjectedLLMBudget = Field(default_factory=ProjectedLLMBudget)


class BusinessValueMetrics(BaseModel):
    """Transparent, formula-driven business value and Before vs. After time-saved metrics."""

    raw_scanned: int
    duplicates_collapsed: int
    expired_or_excluded_filtered: int
    ready_or_conditional_cards: int
    unverified_blocked_flagged: int
    actionable_cards: int
    review_minutes_per_listing_assumption: float
    human_checkpoint_minutes_per_ready_card_assumption: float = 1.0
    human_manual_minutes_per_blocked_card_assumption: float = 2.5
    manual_baseline_minutes: float
    agent_assisted_human_minutes: float
    estimated_minutes_saved: float
    time_saved_pct: float
    scaled_100_manual_minutes: float
    scaled_100_assisted_minutes: float
    scaled_100_saved_minutes: float
    formula_description: str


class PipelineReport(BaseModel):
    """Complete output payload produced by the Opportunity Radar pipeline."""

    generated_at: str
    timezone: str
    profile_name: str
    demo_mode: bool
    business_value: BusinessValueMetrics
    frugality: FrugalityMetrics
    opportunities: list[EvaluatedOpportunity]
    filtered_out: list[FilteredRecord] = Field(default_factory=list)
