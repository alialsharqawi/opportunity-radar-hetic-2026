"""Deterministic-first collection normalization, dedup, scoring, and 403 degradation."""

from __future__ import annotations

import hashlib
import html
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from typing import Any
from zoneinfo import ZoneInfo

from src.schemas import (
    Brief5Q,
    DeadlineStatus,
    EligibilityFlags,
    EvidenceStatus,
    FetchResult,
    FounderProfile,
    PrizeInfo,
    RawOpportunity,
)

TRACKING_QUERY_PARAMS: frozenset[str] = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "source",
    "ticket",
    "si",
})

WAF_BLOCK_MARKERS: tuple[str, ...] = (
    "just a moment...",
    "checking your browser before accessing",
    "cf-browser-verification",
    "attention required! | cloudflare",
    "access denied",
    "enable javascript and cookies to continue",
)

STOPWORDS: frozenset[str] = frozenset({
    "the", "and", "for", "with", "from", "into", "edition", "challenge", "program", "programme",
})

USER_AGENT = "OpportunityRadar-HETIC2026/1.0 (+https://github.com/opportunity-radar)"


def canonicalize_url(raw_url: str) -> str:
    """Normalize URL by stripping tracking params, fragments, and trailing slashes."""
    raw = str(raw_url or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except Exception:
        return raw
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    netloc = f"{host}{port}" if host else parts.netloc.lower()
    path = re.sub(r"/+", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_PARAMS and not k.lower().startswith("utm_")
    ]
    query_pairs.sort()
    query = urllib.parse.urlencode(query_pairs)
    return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))


def make_opportunity_id(canonical_url: str, title: str, organizer: str) -> str:
    """Create a stable 16-char deterministic identifier."""
    seed = canonical_url or f"{organizer.strip().lower()}|{title.strip().lower()}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _normalize_text_tokens(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {t for t in tokens if len(t) >= 2 and t not in STOPWORDS}


def title_similarity(title_a: str, title_b: str) -> float:
    """Compute blended token-Jaccard and sequence similarity for near-duplicate detection."""
    a_clean = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", (title_a or "").lower())).strip()
    b_clean = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", (title_b or "").lower())).strip()
    if not a_clean or not b_clean:
        return 0.0
    if a_clean == b_clean:
        return 1.0
    tok_a = _normalize_text_tokens(a_clean)
    tok_b = _normalize_text_tokens(b_clean)
    jaccard = (len(tok_a & tok_b) / len(tok_a | tok_b)) if (tok_a and tok_b) else 0.0
    seq_ratio = SequenceMatcher(None, a_clean, b_clean).ratio()
    return max(jaccard, 0.55 * jaccard + 0.45 * seq_ratio)


def _norm_host(url: str) -> str:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        return host.removeprefix("www.")
    except Exception:
        return ""


def _norm_organizer(org: str, url: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "", (org or "").lower())
    return cleaned or _norm_host(url)


def _same_deadline_window(dl_a: str | None, dl_b: str | None) -> bool:
    da = (dl_a or "").strip().lower()
    db = (dl_b or "").strip().lower()
    if da == db:
        return True
    if da in ("", "rolling", "unverified") or db in ("", "rolling", "unverified"):
        return False
    # Compare YYYY-MM prefix if full ISO date
    if len(da) >= 7 and len(db) >= 7 and da[:7] == db[:7]:
        return True
    return False


def is_near_duplicate(a: RawOpportunity, b: RawOpportunity) -> bool:
    """Detect exact canonical URL duplicates and near-duplicate events across titles/sources."""
    canon_a = canonicalize_url(a.url)
    canon_b = canonicalize_url(b.url)
    if canon_a and canon_a == canon_b:
        return True

    sim = title_similarity(a.title, b.title)
    org_a = _norm_organizer(a.organizer, a.url)
    org_b = _norm_organizer(b.organizer, b.url)
    host_a = _norm_host(a.url)
    host_b = _norm_host(b.url)

    same_org_or_host = (bool(org_a) and org_a == org_b) or (bool(host_a) and host_a == host_b)
    same_window = _same_deadline_window(a.deadline, b.deadline)

    if sim >= 0.85 and (same_window or same_org_or_host):
        return True
    if sim >= 0.70 and same_org_or_host and same_window:
        return True
    return False


def _richness_score(item: RawOpportunity) -> tuple[int, int, int]:
    """Score record completeness so deduplication keeps the highest-evidence entry."""
    non_blocked = 1 if (item.simulated_http_status or 200) < 400 and not item.simulated_error else 0
    has_deadline = 1 if item.deadline and item.deadline.lower() not in {"", "rolling", "unverified"} else 0
    excerpt_len = len(item.source_excerpt.strip()) + len(item.snippet.strip())
    flags_filled = sum(
        1
        for v in (item.undergrad_eligible, item.requires_company, item.is_online, item.is_free)
        if v is not None
    )
    return (non_blocked, has_deadline + flags_filled, excerpt_len)


def deduplicate_opportunities(items: list[RawOpportunity]) -> tuple[list[RawOpportunity], list[dict[str, Any]]]:
    """Collapse exact canonical URL and near-duplicate events, merging source attribution."""
    kept: list[RawOpportunity] = []
    sources_map: list[list[str]] = []
    merged_titles_map: list[list[str]] = []

    for item in items:
        matched_idx: int | None = None
        for idx, existing in enumerate(kept):
            if is_near_duplicate(existing, item):
                matched_idx = idx
                break

        if matched_idx is None:
            kept.append(item.model_copy(deep=True))
            sources_map.append([item.source] if item.source else [])
            merged_titles_map.append([])
            continue

        cur = kept[matched_idx]
        if _richness_score(item) > _richness_score(cur):
            primary, secondary = item.model_copy(deep=True), cur
        else:
            primary, secondary = cur, item

        # Merge missing fields from secondary into primary
        if not primary.organizer and secondary.organizer:
            primary.organizer = secondary.organizer
        if not primary.source_excerpt and secondary.source_excerpt:
            primary.source_excerpt = secondary.source_excerpt
        if not primary.snippet and secondary.snippet:
            primary.snippet = secondary.snippet
        if not primary.prize_text and secondary.prize_text:
            primary.prize_text = secondary.prize_text
        if (not primary.deadline or primary.deadline.lower() == "rolling") and secondary.deadline:
            primary.deadline = secondary.deadline
        for attr in ("undergrad_eligible", "requires_company", "is_online", "is_free"):
            if getattr(primary, attr) is None and getattr(secondary, attr) is not None:
                setattr(primary, attr, getattr(secondary, attr))

        kept[matched_idx] = primary
        if secondary.source and secondary.source not in sources_map[matched_idx]:
            sources_map[matched_idx].append(secondary.source)
        if primary.source and primary.source not in sources_map[matched_idx]:
            sources_map[matched_idx].insert(0, primary.source)
        if secondary.title and secondary.title != primary.title:
            if secondary.title not in merged_titles_map[matched_idx]:
                merged_titles_map[matched_idx].append(secondary.title)

    metadata = [
        {"sources": sources_map[i], "merged_titles": merged_titles_map[i]}
        for i in range(len(kept))
    ]
    return kept, metadata


def parse_deadline_info(
    raw_deadline: str | None,
    *,
    tz_name: str = "Europe/Paris",
    reference_now: datetime | None = None,
) -> tuple[str, DeadlineStatus, int | None]:
    """Parse deadline string into normalized ISO date, status, and days remaining in target timezone."""
    tz = ZoneInfo(tz_name)
    now_local = reference_now.astimezone(tz) if reference_now else datetime.now(tz)
    today_local = now_local.date()

    raw = (raw_deadline or "").strip()
    low = raw.lower()
    if not raw or low in {"unverified", "unknown", "tbd", "n/a"}:
        return "unverified", "unverified", None
    if low == "rolling":
        return "rolling", "rolling", None

    parsed_date: date | None = None

    # 1. Full ISO datetime with optional Z or offset -> convert to target tz first
    iso_dt_match = re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", raw)
    if iso_dt_match:
        try:
            iso_norm = raw.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso_norm)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            parsed_date = dt.astimezone(tz).date()
        except ValueError:
            parsed_date = None

    # 2. Plain ISO date YYYY-MM-DD
    if parsed_date is None and re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
        try:
            parsed_date = date.fromisoformat(raw)
        except ValueError:
            parsed_date = None

    # 3. Common human date formats
    if parsed_date is None:
        for fmt in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%d/%m/%Y", "%Y/%m/%d"):
            try:
                parsed_date = datetime.strptime(raw, fmt).date()
                break
            except ValueError:
                continue

    if parsed_date is None:
        return raw, "unverified", None

    days_left = (parsed_date - today_local).days
    if days_left < 0:
        status: DeadlineStatus = "expired"
    elif days_left == 0:
        status = "closing_today"
    elif days_left <= 7:
        status = "urgent"
    else:
        status = "upcoming"
    return parsed_date.isoformat(), status, days_left


def extract_prize_info(prize_text: str, snippet: str = "", excerpt: str = "") -> PrizeInfo:
    """Deterministically classify prize into cash, credits, non-cash, zero_value ($0), or unknown."""
    raw = (prize_text or "").strip()
    combined = f"{raw} {snippet} {excerpt}".lower()

    # Check explicit $0 / zero-cash-only signals first
    zero_patterns = (
        r"(?:^|\s)[$€£]\s*0(?:\.0+)?(?:\b|\s)",
        r"\bno\s+cash\s+prize",
        r"\bno\s+monetary\s+awards?",
        r"\bbadges?\s+only\b",
        r"\bcertificate\s+only\b",
        r"\bswag\s+only\b",
        r"\bunpaid\b",
    )
    has_zero_marker = any(re.search(pat, raw.lower() or combined) for pat in zero_patterns)

    # Extract explicit positive currency amounts (not $0)
    currency_matches = re.findall(
        r"(?:([$€£])\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*([kK])?)|(?:([0-9][0-9,]*(?:\.[0-9]+)?)\s*([kK])?\s*(usd|eur|egp)\b)",
        raw or f"{snippet} {excerpt}",
        flags=re.I,
    )

    max_usd = 0.0
    best_display = ""
    is_credits_only = bool(re.search(r"\b(cloud\s+credits?|api\s+credits?|aws\s+credits?|azure\s+credits?|gcp\s+credits?)\b", combined))

    for sym, num1, k1, num2, k2, cur_code in currency_matches:
        num_str = (num1 or num2 or "").replace(",", "")
        if not num_str:
            continue
        try:
            val = float(num_str)
        except ValueError:
            continue
        if k1 or k2:
            val *= 1000.0
        if val <= 0:
            continue
        code = (cur_code or "").upper()
        if sym == "€" or code == "EUR":
            usd_est = val * 1.08
            disp = f"€{int(val):,}" if val.is_integer() else f"€{val:,.2f}"
        elif sym == "£":
            usd_est = val * 1.26
            disp = f"£{int(val):,}" if val.is_integer() else f"£{val:,.2f}"
        elif code == "EGP":
            usd_est = val * 0.02
            disp = f"EGP {int(val):,}"
        else:
            usd_est = val
            disp = f"${int(val):,}" if val.is_integer() else f"${val:,.2f}"

        if usd_est > max_usd:
            max_usd = usd_est
            best_display = disp

    if max_usd > 0 and is_credits_only and "cash" not in combined and "equity-free" not in combined and "grant" not in combined:
        return PrizeInfo(
            has_cash_prize=False,
            cash_amount_display=f"{best_display} (credits)",
            cash_amount_usd_est=0.0,
            prize_type="credits",
            raw_prize_text=raw or best_display,
        )

    if max_usd > 0 and not has_zero_marker:
        return PrizeInfo(
            has_cash_prize=True,
            cash_amount_display=best_display,
            cash_amount_usd_est=round(max_usd, 2),
            prize_type="cash",
            raw_prize_text=raw or best_display,
        )

    if has_zero_marker:
        return PrizeInfo(
            has_cash_prize=False,
            cash_amount_display="$0 (Non-cash)",
            cash_amount_usd_est=0.0,
            prize_type="zero_value",
            raw_prize_text=raw or "$0 / Non-cash",
        )

    if is_credits_only:
        return PrizeInfo(
            has_cash_prize=False,
            cash_amount_display="Cloud/API Credits",
            cash_amount_usd_est=0.0,
            prize_type="credits",
            raw_prize_text=raw or "Cloud/API Credits",
        )

    if any(w in combined for w in ("non-cash", "non cash", "mentorship", "certificate", "badge", "networking", "incubation", "workspace")):
        return PrizeInfo(
            has_cash_prize=False,
            cash_amount_display="Non-cash benefits",
            cash_amount_usd_est=0.0,
            prize_type="non_cash",
            raw_prize_text=raw or "Non-cash mentorship / perks",
        )

    return PrizeInfo(
        has_cash_prize=False,
        cash_amount_display="Unspecified",
        cash_amount_usd_est=0.0,
        prize_type="unknown",
        raw_prize_text=raw or "Unspecified",
    )


def _clean_html_excerpt(raw_html: str, max_chars: int = 420) -> str:
    cleaned = re.sub(r"<(script|style|noscript|svg)\b[^>]*>.*?</\1>", " ", raw_html, flags=re.I | re.S)
    text = html.unescape(re.sub(r"<[^>]+>", " ", cleaned))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        return text[: max_chars - 1].rstrip() + "…"
    return text


def fetch_page_gracefully(
    item: RawOpportunity,
    *,
    fetch_live: bool = False,
    timeout_sec: int = 8,
) -> FetchResult:
    """Inspect a candidate URL with explicit graceful degradation on HTTP 403/WAF/timeout."""
    # Support deterministic simulation hooks (used by demo dataset and unit tests)
    if item.simulated_error:
        return FetchResult(
            ok=False,
            http_status=item.simulated_http_status,
            blocked=True,
            block_reason=item.simulated_error,
            excerpt="",
        )
    if item.simulated_http_status is not None and item.simulated_http_status >= 400:
        code = item.simulated_http_status
        reason = f"HTTP {code} Forbidden / Anti-Bot Protection" if code == 403 else f"HTTP {code} Error"
        return FetchResult(
            ok=False,
            http_status=code,
            blocked=True,
            block_reason=reason,
            excerpt="",
        )

    if not fetch_live:
        return FetchResult(
            ok=True,
            http_status=200,
            blocked=False,
            block_reason="",
            excerpt=item.source_excerpt or item.snippet,
        )

    req = urllib.request.Request(
        item.url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read(200_000).decode("utf-8", errors="ignore")
            low = raw[:6000].lower()
            if any(marker in low for marker in WAF_BLOCK_MARKERS):
                return FetchResult(
                    ok=False,
                    http_status=status,
                    blocked=True,
                    block_reason="WAF / Bot verification challenge detected",
                    excerpt="",
                )
            excerpt = _clean_html_excerpt(raw) or item.source_excerpt or item.snippet
            return FetchResult(ok=200 <= status < 400, http_status=status, blocked=False, excerpt=excerpt)
    except urllib.error.HTTPError as exc:
        return FetchResult(
            ok=False,
            http_status=exc.code,
            blocked=True,
            block_reason=f"HTTP {exc.code} ({exc.reason})",
            excerpt="",
        )
    except TimeoutError:
        return FetchResult(
            ok=False,
            http_status=None,
            blocked=True,
            block_reason=f"Request timed out after {timeout_sec}s",
            excerpt="",
        )
    except Exception as exc:
        return FetchResult(
            ok=False,
            http_status=None,
            blocked=True,
            block_reason=f"Network error: {str(exc)[:120]}",
            excerpt="",
        )


def build_team_requirement_text(item: RawOpportunity) -> str:
    if item.min_team_size and item.max_team_size:
        if item.min_team_size == item.max_team_size == 1:
            return "Solo only (1 member)"
        return f"Team of {item.min_team_size}-{item.max_team_size}"
    if item.min_team_size:
        return f"Minimum {item.min_team_size} members"
    if item.max_team_size:
        return f"Up to {item.max_team_size} members"
    return "Individual or Team"


def evaluate_eligibility_and_score(
    item: RawOpportunity,
    *,
    profile: FounderProfile,
    prize: PrizeInfo,
    deadline_status: DeadlineStatus,
    days_left: int | None,
    fetch_res: FetchResult,
) -> tuple[EvidenceStatus, str, list[str], int, list[str]]:
    """Deterministically evaluate hard blockers, evidence status, and weighted fit score."""
    blockers: list[str] = []
    breakdown: list[str] = []

    if fetch_res.blocked:
        evidence_status: EvidenceStatus = "UNVERIFIED_BLOCKED"
        evidence_reason = fetch_res.block_reason or "Source blocked automated verification"
    else:
        evidence_reason = "Source excerpt and eligibility metadata verified"
        evidence_status = "Verified"

    # Check hard eligibility constraints against FounderProfile
    f = profile.founder
    if item.requires_company is True and not f.has_registered_company:
        blockers.append("Requires registered legal company")
    if item.invite_only and not f.allow_invite_only:
        blockers.append("Invite-only / B2B closed access")
    if f.academic_status == "student" and item.undergrad_eligible is False:
        blockers.append("Not open to current students")
    if f.require_free_entry and item.is_free is False:
        blockers.append("Paid entry or registration fee")
    if item.min_team_size is not None and f.team_size < item.min_team_size:
        blockers.append(f"Team size mismatch (requires >= {item.min_team_size}, profile has {f.team_size})")
    if item.max_team_size is not None and f.team_size > item.max_team_size:
        blockers.append(f"Team size mismatch (max {item.max_team_size}, profile has {f.team_size})")

    missing_core_flags = any(
        val is None for val in (item.undergrad_eligible, item.requires_company, item.is_free)
    )
    if evidence_status != "UNVERIFIED_BLOCKED" and (blockers or missing_core_flags or deadline_status == "unverified"):
        evidence_status = "Conditional"
        if blockers:
            evidence_reason = "; ".join(blockers)
        elif missing_core_flags:
            evidence_reason = "Some eligibility flags could not be confirmed from the listing"

    # Weighted deterministic scoring (baseline 50)
    score = 50
    blob = f"{item.title} {item.organizer} {item.snippet} {item.source_excerpt} {item.location}".lower()

    boost_hits = [kw for kw in profile.interests.boost_keywords if kw.lower() in blob]
    if boost_hits:
        pts = min(25, len(boost_hits) * 5)
        score += pts
        breakdown.append(f"+{pts} keyword match ({', '.join(boost_hits[:4])})")

    if item.track.lower() in {t.lower() for t in f.target_tracks}:
        score += 8
        breakdown.append(f"+8 target track ({item.track})")

    loc_low = item.location.lower()
    if item.is_online is True or "online" in loc_low or "remote" in loc_low:
        score += 7
        breakdown.append("+7 remote/online accessible")
    elif any(pref.lower() in loc_low for pref in f.preferred_locations):
        score += 8
        breakdown.append("+8 preferred location")

    if prize.has_cash_prize:
        pts = 10 if prize.cash_amount_usd_est >= 5000 else 6
        score += pts
        breakdown.append(f"+{pts} verified cash prize ({prize.cash_amount_display})")
    elif prize.prize_type == "credits":
        score += 4
        breakdown.append("+4 cloud/API credits")
    elif prize.prize_type == "zero_value":
        score -= 6
        breakdown.append("-6 $0 / non-cash prize only")

    if blockers:
        penalty = min(35, len(blockers) * 18)
        score -= penalty
        breakdown.append(f"-{penalty} eligibility blocker(s)")

    if fetch_res.blocked:
        score = min(score, 45)
        breakdown.append("capped <=45 due to UNVERIFIED_BLOCKED source")
    elif deadline_status == "unverified":
        score -= 8
        breakdown.append("-8 unverified deadline")
    elif days_left is not None and 0 <= days_left <= 3:
        score -= 4
        breakdown.append("-4 tight deadline (<=3 days)")

    bounded = max(10, min(99, score))
    return evidence_status, evidence_reason, blockers, bounded, breakdown


def build_devils_advocate_flags(
    item: RawOpportunity,
    *,
    prize: PrizeInfo,
    evidence_status: EvidenceStatus,
    blockers: list[str],
    days_left: int | None,
    fetch_res: FetchResult,
) -> list[str]:
    """Generate concise, skeptical red flags so founders question ROI before applying."""
    flags: list[str] = []
    if fetch_res.blocked:
        flags.append(
            f"Source blocked automated check ({fetch_res.block_reason}). Deadline, rules, and prize are unconfirmed — verify manually before committing."
        )
    if prize.prize_type == "zero_value":
        flags.append("$0 / non-cash badge-only award — evaluate networking/portfolio value before spending build hours.")
    elif prize.prize_type == "non_cash":
        flags.append("No direct cash prize detected; value depends on mentorship or incubator access.")
    for blk in blockers:
        flags.append(f"Eligibility blocker: {blk}.")
    if days_left is not None and 0 <= days_left <= 4:
        flags.append(f"Very tight submission window ({days_left} day(s) left) — high rush risk.")
    if item.deadline and item.deadline.lower() == "rolling":
        flags.append("Rolling intake — confirm whether the current cohort is actively reviewing applications.")
    if not item.organizer or item.organizer.lower() in {"unknown", "community"}:
        flags.append("Organizer credentials are thin — verify host track record before sharing proprietary IP.")
    if evidence_status == "Conditional" and not blockers:
        flags.append("Missing fine-print details (e.g., IP terms, fees, or student status) — check official FAQ.")
    if not flags:
        flags.append("No major red flags detected, but confirm IP ownership and time-to-submit ROI before starting.")
    return flags[:4]


def build_deterministic_brief(
    item: RawOpportunity,
    *,
    prize: PrizeInfo,
    evidence_status: EvidenceStatus,
    fetch_res: FetchResult,
) -> Brief5Q:
    """Build a structured 5-question founder brief strictly from verified inputs (never fabricating)."""
    org_name = item.organizer or "Unspecified organizer"
    if fetch_res.blocked:
        return Brief5Q(
            organizer_legitimacy=f"{org_name} — unverified because target page returned {fetch_res.block_reason}.",
            actual_offering="Unconfirmed while page is blocked; do not assume cash prize or perks without opening the official link.",
            format_commitment=f"{item.location} ({item.track}); format details require manual page inspection.",
            recurrence_scarcity=item.recurrence or "Unknown",
            effort_vs_roi="High uncertainty until verified: open URL manually to check rules before investing team time.",
        )

    offering = (
        f"{prize.cash_amount_display} ({prize.prize_type.replace('_', ' ')})"
        if prize.cash_amount_display
        else (prize.raw_prize_text or "Details in listing snippet")
    )
    online_label = "Online / Remote" if item.is_online else item.location
    team_txt = build_team_requirement_text(item)
    return Brief5Q(
        organizer_legitimacy=f"{org_name} (source: {item.source}; evidence status: {evidence_status}).",
        actual_offering=f"{offering}. {item.snippet[:160]}".strip(),
        format_commitment=f"{online_label} · {item.track.title()} · {team_txt} · Stage: {item.stage_requirement}.",
        recurrence_scarcity=item.recurrence or "Annual / Cohort-based",
        effort_vs_roi=f"Stage required: {item.stage_requirement}. Check submission deliverables vs. {prize.cash_amount_display or 'non-cash'} upside.",
    )
