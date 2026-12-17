"""Hybrid deterministic-first Opportunity Radar pipeline."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from src.deterministic import (
    build_deterministic_brief,
    build_devils_advocate_flags,
    build_team_requirement_text,
    canonicalize_url,
    deduplicate_opportunities,
    evaluate_eligibility_and_score,
    extract_prize_info,
    fetch_page_gracefully,
    make_opportunity_id,
    parse_deadline_info,
)
from src.llm_provider import (
    FrugalityTracker,
    FrugalLLMProvider,
    ProviderConfig,
    estimate_live_llm_budget,
)
from src.schemas import (
    BusinessValueMetrics,
    EligibilityFlags,
    EvaluatedOpportunity,
    FilteredRecord,
    FounderProfile,
    PipelineReport,
    PrizeInfo,
    RawOpportunity,
)


def load_founder_profile(profile_path: Path | None) -> FounderProfile:
    """Load FounderProfile from YAML file or return clean generic defaults."""
    if profile_path and profile_path.exists():
        raw = yaml.safe_load(profile_path.read_text(encoding="utf-8")) or {}
        return FounderProfile.model_validate(raw)
    return FounderProfile()


def load_raw_opportunities(input_path: Path) -> list[RawOpportunity]:
    """Load and Pydantic-validate raw opportunity records from JSON."""
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    records = raw.get("opportunities", raw) if isinstance(raw, dict) else raw
    if not isinstance(records, list):
        raise ValueError(f"Expected a list of opportunities in {input_path}")
    return [RawOpportunity.model_validate(item) for item in records]


def run_pipeline(
    *,
    input_path: Path,
    profile_path: Path | None = None,
    provider_config: ProviderConfig | None = None,
    demo_mode: bool = False,
    fetch_live: bool = False,
    timezone_override: str | None = None,
    review_minutes_override: float | None = None,
    reference_now: datetime | None = None,
    llm_transport: Any = None,
) -> PipelineReport:
    """Execute the full deterministic-first + optional frugal LLM pipeline."""
    profile = load_founder_profile(profile_path)
    tz_name = timezone_override or profile.timezone
    review_min = (
        review_minutes_override
        if review_minutes_override is not None
        else profile.assumptions.review_minutes_per_listing
    )

    cfg = provider_config or ProviderConfig.from_env(
        provider_override="demo" if demo_mode else None
    )
    if demo_mode:
        cfg.provider = "demo"
        cfg.model = "deterministic-demo"

    tracker = FrugalityTracker(provider=cfg.provider, model=cfg.model)
    provider = FrugalLLMProvider(config=cfg, transport=llm_transport)

    raw_items = load_raw_opportunities(input_path)
    tracker.record_deterministic_step()  # raw ingestion & schema validation

    deduped_items, dedup_meta = deduplicate_opportunities(raw_items)
    duplicates_collapsed = len(raw_items) - len(deduped_items)
    tracker.record_deterministic_step()  # canonical + near-duplicate deduplication
    if duplicates_collapsed > 0:
        tracker.record_skipped_llm(duplicates_collapsed)

    evaluated: list[EvaluatedOpportunity] = []
    filtered_out: list[FilteredRecord] = []
    excl_keywords = [k.lower() for k in profile.interests.exclude_keywords if k]
    llm_eligible_count = 0

    for idx, item in enumerate(deduped_items):
        meta = dedup_meta[idx]
        blob = f"{item.title} {item.organizer} {item.snippet} {item.source_excerpt}".lower()

        # 1. Deterministic exclusion filter (word-boundary aware, ignoring explicit 'no <kw>' negations)
        matched_excl = next(
            (kw for kw in excl_keywords if re.search(rf"(?<!\bno\s)\b{re.escape(kw)}\b", blob)),
            None,
        )
        if matched_excl:
            filtered_out.append(
                FilteredRecord(
                    title=item.title,
                    organizer=item.organizer or "Unknown",
                    url=item.url,
                    reason=f"Excluded keyword match: '{matched_excl}'",
                )
            )
            tracker.record_deterministic_step()
            tracker.record_skipped_llm()
            continue

        # 2. HTTP inspection / graceful degradation for 403, WAF, or timeout
        fetch_res = fetch_page_gracefully(item, fetch_live=fetch_live)
        tracker.record_deterministic_step()

        if fetch_res.blocked:
            # Never fabricate deadline, prize, or unconfirmed eligibility for blocked sources
            norm_deadline = "unverified"
            deadline_status = "unverified"
            days_left = None
            prize = PrizeInfo(
                has_cash_prize=False,
                cash_amount_display="Unverified (Blocked)",
                cash_amount_usd_est=0.0,
                prize_type="unknown",
                raw_prize_text="Unverified — source blocked automated check",
            )
            elig_flags = EligibilityFlags(
                undergrad_eligible=None,
                requires_company=None,
                is_online=item.is_online,
                is_free=None,
                invite_only=item.invite_only,
                team_requirement="Unverified (open link manually)",
                stage_requirement="Unverified (open link manually)",
            )
            excerpt_text = ""
        else:
            norm_deadline, deadline_status, days_left = parse_deadline_info(
                item.deadline, tz_name=tz_name, reference_now=reference_now
            )
            tracker.record_deterministic_step()
            if deadline_status == "expired":
                filtered_out.append(
                    FilteredRecord(
                        title=item.title,
                        organizer=item.organizer or "Unknown",
                        url=item.url,
                        reason=f"Expired deadline ({norm_deadline})",
                    )
                )
                tracker.record_skipped_llm()
                continue

            excerpt_text = fetch_res.excerpt or item.source_excerpt or item.snippet
            prize = extract_prize_info(item.prize_text, item.snippet, excerpt_text)
            elig_flags = EligibilityFlags(
                undergrad_eligible=item.undergrad_eligible,
                requires_company=item.requires_company,
                is_online=item.is_online,
                is_free=item.is_free,
                invite_only=item.invite_only,
                team_requirement=build_team_requirement_text(item),
                stage_requirement=item.stage_requirement,
            )

        evidence_status, evidence_reason, blockers, fit_score, breakdown = evaluate_eligibility_and_score(
            item,
            profile=profile,
            prize=prize,
            deadline_status=deadline_status,
            days_left=days_left,
            fetch_res=fetch_res,
        )
        tracker.record_deterministic_step()

        det_brief = build_deterministic_brief(
            item, prize=prize, evidence_status=evidence_status, fetch_res=fetch_res
        )
        det_da_flags = build_devils_advocate_flags(
            item,
            prize=prize,
            evidence_status=evidence_status,
            blockers=blockers,
            days_left=days_left,
            fetch_res=fetch_res,
        )
        why_it_fits = (
            f"Matches {item.track} track ({', '.join(breakdown[:2])})"
            if breakdown
            else f"Listed under {item.track}; verify strategic alignment."
        )
        if fetch_res.blocked:
            why_it_fits = "Source blocked automated inspection — manual verification required before acting."

        enrichment_mode = "blocked_unverified" if fetch_res.blocked else "deterministic"
        final_brief = det_brief
        final_why = why_it_fits
        final_da = det_da_flags

        # 3. Optional frugal LLM synthesis ONLY on accessible, non-expired, relevant records
        is_llm_eligible = (not fetch_res.blocked) and (fit_score >= 45)
        if is_llm_eligible:
            llm_eligible_count += 1
        if cfg.provider != "demo" and is_llm_eligible:
            llm_out = provider.enrich_opportunity(
                context_payload={
                    "title": item.title,
                    "organizer": item.organizer,
                    "track": item.track,
                    "location": item.location,
                    "deadline": norm_deadline,
                    "prize": prize.cash_amount_display,
                    "snippet": item.snippet,
                    "source_excerpt": excerpt_text[:1200],
                    "profile_summary": {
                        "academic_status": profile.founder.academic_status,
                        "has_registered_company": profile.founder.has_registered_company,
                        "team_size": profile.founder.team_size,
                    },
                },
                tracker=tracker,
            )
            if llm_out is not None:
                final_brief = llm_out.brief
                final_why = llm_out.why_it_fits
                # Merge deterministic safety/blocker flags with LLM skeptical flags
                combined_da = list(dict.fromkeys(det_da_flags + llm_out.devils_advocate_flags))
                final_da = combined_da[:4]
                enrichment_mode = "llm_validated"
        else:
            tracker.record_skipped_llm()

        canon = canonicalize_url(item.url)
        opp_id = item.id or make_opportunity_id(canon, item.title, item.organizer)

        evaluated.append(
            EvaluatedOpportunity(
                id=opp_id,
                title=item.title,
                organizer=item.organizer or "Unspecified",
                url=item.url,
                canonical_url=canon,
                sources=meta["sources"],
                merged_duplicate_titles=meta["merged_titles"],
                track=item.track,
                location=item.location,
                deadline=norm_deadline,
                deadline_status=deadline_status,
                days_left=days_left,
                evidence_status=evidence_status,
                evidence_reason=evidence_reason,
                http_status=fetch_res.http_status,
                source_excerpt=excerpt_text[:400],
                prize=prize,
                eligibility=elig_flags,
                blocker_reasons=blockers,
                fit_score=fit_score,
                score_breakdown=breakdown,
                why_it_fits=final_why,
                devils_advocate=final_da,
                brief=final_brief,
                is_synthetic=item.is_synthetic,
                enrichment_mode=enrichment_mode,
            )
        )

    # Deterministic ranking: Verified/Conditional by fit_score desc then closest deadline; Blocked below
    evaluated.sort(
        key=lambda o: (
            1 if o.evidence_status == "UNVERIFIED_BLOCKED" else 0,
            -o.fit_score,
            o.days_left if o.days_left is not None else 99999,
            o.title.lower(),
        )
    )

    unverified_count = sum(1 for o in evaluated if o.evidence_status == "UNVERIFIED_BLOCKED")
    ready_or_conditional = len(evaluated) - unverified_count

    human_ready_min = 1.0
    human_blocked_min = 2.5
    raw_count = len(raw_items)
    manual_baseline_min = round(raw_count * review_min, 1)
    assisted_human_min = round(
        (ready_or_conditional * human_ready_min) + (unverified_count * human_blocked_min), 1
    )
    minutes_saved = round(max(0.0, manual_baseline_min - assisted_human_min), 1)
    time_saved_pct = round((minutes_saved / manual_baseline_min) * 100.0, 1) if manual_baseline_min > 0 else 0.0

    # Illustrative scaled 100-listing weekly batch using observed pass-through ratios
    if raw_count > 0:
        scale = 100.0 / raw_count
        s100_ready = round(ready_or_conditional * scale)
        s100_blocked = round(unverified_count * scale)
    else:
        s100_ready, s100_blocked = 0, 0
    s100_manual = round(100.0 * review_min, 1)
    s100_assisted = round((s100_ready * human_ready_min) + (s100_blocked * human_blocked_min), 1)
    s100_saved = round(max(0.0, s100_manual - s100_assisted), 1)

    projected_budget = estimate_live_llm_budget(
        raw_scanned=raw_count,
        eligible_items_for_llm=llm_eligible_count,
    )

    now_dt = reference_now.astimezone(ZoneInfo(tz_name)) if reference_now else datetime.now(ZoneInfo(tz_name))

    return PipelineReport(
        generated_at=now_dt.isoformat(timespec="seconds"),
        timezone=tz_name,
        profile_name=profile.profile_name,
        demo_mode=(cfg.provider == "demo"),
        business_value=BusinessValueMetrics(
            raw_scanned=raw_count,
            duplicates_collapsed=duplicates_collapsed,
            expired_or_excluded_filtered=len(filtered_out),
            ready_or_conditional_cards=ready_or_conditional,
            unverified_blocked_flagged=unverified_count,
            actionable_cards=len(evaluated),
            review_minutes_per_listing_assumption=review_min,
            human_checkpoint_minutes_per_ready_card_assumption=human_ready_min,
            human_manual_minutes_per_blocked_card_assumption=human_blocked_min,
            manual_baseline_minutes=manual_baseline_min,
            agent_assisted_human_minutes=assisted_human_min,
            estimated_minutes_saved=minutes_saved,
            time_saved_pct=time_saved_pct,
            scaled_100_manual_minutes=s100_manual,
            scaled_100_assisted_minutes=s100_assisted,
            scaled_100_saved_minutes=s100_saved,
            formula_description=(
                f"Before ({raw_count} × {review_min:g}m = {manual_baseline_min:g}m) − "
                f"After ({ready_or_conditional} ready × {human_ready_min:g}m + "
                f"{unverified_count} blocked × {human_blocked_min:g}m = {assisted_human_min:g}m) "
                f"= {minutes_saved:g}m saved ({time_saved_pct:g}%)"
            ),
        ),
        frugality=tracker.snapshot(projected_live_budget=projected_budget),
        opportunities=evaluated,
        filtered_out=filtered_out,
    )
