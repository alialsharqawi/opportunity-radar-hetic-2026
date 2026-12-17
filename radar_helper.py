#!/usr/bin/env python3
"""
Egypt Opportunity Radar Helper v6.0 (Multi-Connector Collector, Unified Store, Renderer, Notifier & Reminders)
Core commands remain Python 3.10+ stdlib-compatible (JSON fallback); run via `.venv/bin/python` for Postgres + pgvector,
Playwright, fastembed, and FastAPI.

Commands:
  .venv/bin/python radar_helper.py pre [--days 14] [--no-rss] [--no-health-check] [--no-portals] [--no-prefetch]
      Fetches RSS/Atom feeds (feeds.json) + Devpost Expanded API + GDG Egypt API + MLH +
      Egyptian & Global Portals (sources_egypt.json) + Public Telegram channels + approved Scout items,
      runs parallel link health checks + detail-page pre-fetch, and writes prestep_digest.json +
      compact per-worker slices in work/slice_<worker>.json (6 v6 workers or legacy3).

  .venv/bin/python radar_helper.py stage2-prep --input work/worker_*.json --output work/stage2_input.json
      Computes embeddings/duplicate clusters/ambiguous items for optional Stage 2 synthesizer.

  .venv/bin/python radar_helper.py merge --input f1.json [f2.json ...] [--decisions stage2_decisions.json] --output enriched_today.json
      Deterministically merges worker JSON outputs into the unified store (Postgres + history.json mirror),
      preserves user_status & notes, applies eligibility_flags + personal_filter, computes fit_score,
      badges, days_left, calendar_url, and writes enriched_today.json.

  .venv/bin/python radar_helper.py render --enriched enriched_today.json --output report.html
  .venv/bin/python radar_helper.py notify --enriched enriched_today.json --report report.html
  .venv/bin/python radar_helper.py publish [--limit 10] [--dry-run]
  .venv/bin/python radar_helper.py remind [--dry-run] [--no-desktop] [--no-telegram]
  .venv/bin/python radar_helper.py mark --id <ID> --status <none|saved|applied|dismissed> [--note "..."]
  .venv/bin/python radar_helper.py unreject --id <ID>
  .venv/bin/python radar_helper.py sync-state --file radar_user_state.json [--rerender]
  .venv/bin/python radar_helper.py serve [--host 127.0.0.1] [--port 8765]
  .venv/bin/python radar_helper.py user create|token ...
  .venv/bin/python radar_helper.py store status|export|sync-from-json
"""

from __future__ import annotations

import argparse
import concurrent.futures
import email.utils
import hashlib
import html
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

# Ensure sibling modules (radar_collectors.py, radar_render.py, radar_rules.py) are importable
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import radar_rules as rr
import radar_store as rstore

# ===================== Configuration =====================

RADAR_VERSION = "6.0"
CAIRO_TZ = ZoneInfo("Africa/Cairo")
STATE_DIR = Path(__file__).resolve().parent
HISTORY_FILE = STATE_DIR / "history.json"
DIGEST_FILE = STATE_DIR / "prestep_digest.json"
WORK_DIR = STATE_DIR / "work"
ENRICHED_FILE = STATE_DIR / "enriched_today.json"
PROFILE_FILE = STATE_DIR / "profile.json"
REMINDER_LOG_FILE = STATE_DIR / "reminder_log.json"
NOTIFY_ENV_FILE = STATE_DIR / "notify.env"
DESKTOP_DIR = Path(os.environ.get("RADAR_REPORT_DIR", str(STATE_DIR / "dist")))

DEFAULT_WORKERS: tuple[str, ...] = (
    "egypt_events",
    "egypt_institutions",
    "internships",
    "hackathons",
    "incubators",
    "grants",
)
LEGACY_WORKERS: tuple[str, ...] = ("egypt", "hackathons", "founders")
BRIEF_KEYS: tuple[str, ...] = (
    "organizer_profile",
    "what_and_goal",
    "agenda_and_flow",
    "recurrence_and_rarity",
    "effort_and_deliverables",
)
VALID_FLAG_TRACKS = {"hackathon", "incubator", "internship", "grant", "event", "course", "competition"}


DEFAULT_MAX_CANDIDATES_PER_WORKER = 50
DEFAULT_MAX_BACKFILL_PER_WORKER = 8
DEFAULT_PREFETCH_TIMEOUT_SEC = 7
DEFAULT_PREFETCH_MAX_BYTES = 350_000
DEFAULT_PREFETCH_MAX_CHARS = 4500

PREFETCH_SKIP_HOSTS: frozenset[str] = frozenset({
    "facebook.com",
    "m.facebook.com",
    "fb.com",
    "fb.me",
    "instagram.com",
    "linkedin.com",
    "x.com",
    "twitter.com",
    "t.me",
    "telegram.me",
    "tiktok.com",
})

PREFETCH_SKIP_EXTS: tuple[str, ...] = (
    ".pdf", ".zip", ".rar", ".7z", ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".svg", ".mp4", ".mp3", ".webm", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
)

PREFETCH_BLOCK_MARKERS: tuple[str, ...] = (
    "just a moment...",
    "checking your browser before accessing",
    "cf-browser-verification",
    "attention required! | cloudflare",
    "enable javascript and cookies to continue",
    "log in to facebook",
    "sign in to continue",
    "access denied",
)

PREFETCH_JSONLD_TYPES: frozenset[str] = frozenset({
    "event",
    "jobposting",
    "scholarship",
    "course",
    "educationaloccupationalprogram",
    "hackathon",
    "competition",
    "grant",
    "fundingscheme",
    "offer",
})


def _cand_priority(c: dict[str, Any]) -> tuple[int, int, str]:
    hint = str(c.get("track_hint", ""))
    snip = str(c.get("snippet", ""))
    is_jsonld = 0 if snip.startswith("[JSON-LD]") else 1
    prio_map = {
        "scout": 0,
        "hackathon_api": 0,
        "egypt_event": 1,
        "internships": 1,
        "telegram_channel": 1,
        "egypt_incubator": 2,
        "egypt_community": 2,
        "alert": 2,
        "incubators_grants": 3,
        "fellowships_grants": 3,
        "egypt_university": 4,
        "startup_ecosystem": 5,
    }
    if c.get("scout_id"):
        return (-1, 0, str(c.get("source", "")))  # approved Scout items are never capped out
    return (prio_map.get(hint, 4), is_jsonld, str(c.get("source", "")))


def select_worker_candidates(cands: list[dict[str, Any]], max_per_worker: int) -> tuple[list[dict[str, Any]], int]:
    """Order a worker's candidates with Scouts first, then per-source round-robin preserving intra-source rank.

    Returns (selected_candidates, dropped_count). Dropped candidates are never recorded as seen.
    """
    scouts = [c for c in cands if c.get("scout_id")]
    regular = [c for c in cands if not c.get("scout_id")]

    scouts.sort(key=_cand_priority)
    regular.sort(key=_cand_priority)

    buckets: dict[str, deque[dict[str, Any]]] = {}
    for c in regular:
        src_key = str(c.get("source") or "").strip() or "_unknown"
        buckets.setdefault(src_key, deque()).append(c)

    rr_regular: list[dict[str, Any]] = []
    active_buckets = list(buckets.values())
    while active_buckets:
        next_active: list[deque[dict[str, Any]]] = []
        for bucket in active_buckets:
            rr_regular.append(bucket.popleft())
            if bucket:
                next_active.append(bucket)
        active_buckets = next_active

    ordered = scouts + rr_regular
    if max_per_worker > 0 and len(ordered) > max_per_worker:
        return ordered[:max_per_worker], len(ordered) - max_per_worker
    return ordered, 0


_SLICE_TRACKED_CARRY_KEYS: tuple[str, ...] = (
    "location",
    "eligibility_level",
    "eligibility_notes",
    "team_requirement",
    "stage_requirement",
    "benefits",
    "why_it_fits",
    "eligibility_flags",
    "brief",
    "needs_review",
    "ambiguity_reason",
)


def _enrich_slice_tracked(summary: dict[str, Any], rec: dict[str, Any] | None) -> dict[str, Any]:
    """Attach persisted detail fields (brief, eligibility_flags, etc.) to a worker-slice tracked entry."""
    enriched = dict(summary)
    if not isinstance(rec, dict):
        return enriched
    for key in _SLICE_TRACKED_CARRY_KEYS:
        val = rec.get(key)
        if val not in (None, "", {}, []):
            enriched[key] = val
    return enriched


def get_max_candidates_per_worker() -> int:
    """Per-worker cap on unseen candidates handed to Stage 1 (0 = unlimited).

    Candidates beyond the cap are only left out of today's slice. They are NOT written to
    history (the only 'seen' registry), so they reappear as unseen on the next run.
    """
    raw = os.environ.get("RADAR_MAX_CANDIDATES_PER_WORKER", "").strip()
    if not raw:
        return DEFAULT_MAX_CANDIDATES_PER_WORKER
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_MAX_CANDIDATES_PER_WORKER


def get_max_backfill_per_worker() -> int:
    """Bounded per-worker cap for legacy tracked items missing brief/eligibility_flags (0 = unlimited)."""
    raw = os.environ.get("RADAR_MAX_BACKFILL_PER_WORKER", "").strip()
    if not raw:
        return DEFAULT_MAX_BACKFILL_PER_WORKER
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_MAX_BACKFILL_PER_WORKER


def get_active_workers() -> tuple[tuple[str, ...], bool]:
    raw = os.environ.get("RADAR_WORKERS", "").strip()
    if not raw:
        return DEFAULT_WORKERS, False
    if raw.lower() == "legacy3":
        return LEGACY_WORKERS, True
    parts = [p.strip() for p in re.split(r"[\s,]+", raw) if p.strip()]
    if not parts:
        return DEFAULT_WORKERS, False
    is_leg = tuple(parts) == LEGACY_WORKERS or all(p in LEGACY_WORKERS for p in parts)
    return tuple(parts), is_leg

LOOKBACK_DAYS = 14
REJECTION_MEMORY_DAYS = 45
FEED_TIMEOUT_SEC = 12
HEALTH_TIMEOUT_SEC = 7
MAX_ITEMS_PER_FEED = 20

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
RSS_READER_UA = f"EgyptOpportunityRadar/{RADAR_VERSION} (+https://localhost; RSS Reader)"

VALID_USER_STATUSES = {"none", "saved", "applied", "dismissed"}

# Fallback ecosystem RSS/Atom feeds (used only if feeds.json is missing/unreadable)
ECOSYSTEM_FEEDS: list[dict[str, str]] = [
    {"name": "Wamda", "url": "https://www.wamda.com/feed", "track_hint": "startup_ecosystem", "vertical": "business", "worker": "incubators"},
    {"name": "MENAbytes", "url": "https://www.menabytes.com/feed/", "track_hint": "startup_ecosystem", "vertical": "business", "worker": "incubators"},
    {"name": "WAYA", "url": "https://waya.media/feed/", "track_hint": "startup_ecosystem", "vertical": "business", "worker": "incubators"},
    {"name": "VC4A Programs", "url": "https://vc4a.com/programs/feed/", "track_hint": "incubators_grants", "vertical": "grants", "worker": "grants"},
    {"name": "Flat6Labs", "url": "https://flat6labs.com/feed/", "track_hint": "startup_ecosystem", "vertical": "business", "worker": "incubators"},
    {"name": "Entrepreneur ME", "url": "https://www.entrepreneur.com/en-ae/feed", "track_hint": "startup_ecosystem", "vertical": "business", "worker": "incubators"},
    {"name": "Opportunities Corners", "url": "https://opportunitiescorners.com/feed/", "track_hint": "fellowships_grants", "vertical": "grants", "worker": "grants"},
    {"name": "After School Africa", "url": "https://www.afterschoolafrica.com/feed/", "track_hint": "fellowships_grants", "vertical": "grants", "worker": "grants"},
]

# Fallback Google Alerts RSS URLs (used only if feeds.json is missing/unreadable)
GOOGLE_ALERTS_FEEDS: list[dict[str, str]] = [
    {"name": "GAlert - Egypt AR", "url": "https://www.google.com/alerts/feeds/05651452697924094945/5283772982481755911", "track_hint": "alert", "vertical": "tech", "worker": "egypt_events"},
    {"name": "GAlert - Egypt EN", "url": "https://www.google.com/alerts/feeds/05651452697924094945/12034098623738120150", "track_hint": "alert", "vertical": "tech", "worker": "egypt_events"},
    {"name": "GAlert - AI Fellowships", "url": "https://www.google.com/alerts/feeds/05651452697924094945/15214982121697373578", "track_hint": "alert", "vertical": "grants", "worker": "grants"},
    {"name": "GAlert - Luma Egypt", "url": "https://www.google.com/alerts/feeds/05651452697924094945/2099788308433522382", "track_hint": "alert", "vertical": "tech", "worker": "egypt_events"},
    {"name": "GAlert - Devpost AI", "url": "https://www.google.com/alerts/feeds/05651452697924094945/234569925482363157", "track_hint": "alert", "vertical": "tech", "worker": "hackathons"},
]

CLOSED_PAGE_PATTERNS = [
    "submissions are closed",
    "submission period has ended",
    "applications are closed",
    "applications are now closed",
    "application deadline has passed",
    "this hackathon has ended",
    "hackathon has ended",
    "registration is closed",
    "event has ended",
    "winners announced",
    "انتهى موعد التقديم",
    "أغلق باب التقديم",
    "تم إغلاق باب التقديم",
]

TRACKING_QUERY_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source", "si", "ticket",
}


# ===================== Helpers =====================

def now_cairo() -> datetime:
    return datetime.now(CAIRO_TZ)


def load_profile() -> dict[str, Any]:
    for candidate in (PROFILE_FILE, STATE_DIR / "profile.example.json"):
        if candidate.exists():
            try:
                d = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    return d
            except Exception:
                pass
    return {}


def canonicalize_url(raw_url: str) -> str:
    """Normalize URL to avoid duplicate entries from tracking/ticket params, www., or trailing slashes."""
    if not raw_url:
        return ""
    url = raw_url.strip()
    try:
        parsed = urllib.parse.urlsplit(url)
        scheme = (parsed.scheme or "https").lower()
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        path = re.sub(r"/+$", "", parsed.path or "")
        query_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        clean_pairs = sorted(
            (k, v)
            for k, v in query_pairs
            if k.lower() not in TRACKING_QUERY_PARAMS and not k.lower().startswith("utm_")
        )
        query = urllib.parse.urlencode(clean_pairs)
        return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))
    except Exception:
        return url.rstrip("/")


def is_root_only_url(canon_url: str) -> bool:
    """Return True for apex/home URLs without path/query (e.g. https://lablab.ai),
    while treating event-specific subdomains (e.g. https://codegeist2026.devpost.com) as specific."""
    if not canon_url:
        return True
    try:
        parsed = urllib.parse.urlsplit(canon_url)
        if parsed.path or parsed.query:
            return False
        host = parsed.netloc.lower().split(":")[0]
        parts = host.split(".")
        second_level_tlds = {"co", "com", "org", "edu", "gov", "ac", "net"}
        if len(parts) <= 2:
            return True
        if len(parts) == 3 and parts[1] in second_level_tlds and len(parts[2]) == 2:
            return True
        return False
    except Exception:
        return False


def _legacy_url_id(url: str) -> str | None:
    canon = canonicalize_url(url)
    if not canon:
        return None
    return hashlib.sha256(f"url:{canon}".encode("utf-8")).hexdigest()[:16]


def make_opportunity_id(url: str = "", org: str = "", title: str = "", deadline: str = "") -> str:
    canon = canonicalize_url(url)
    norm_title = re.sub(r"\s+", " ", title.strip().lower())
    if canon and not is_root_only_url(canon):
        key = f"url:{canon}"
    elif canon and norm_title:
        key = f"root:{canon}|{norm_title}"
    elif canon:
        key = f"url:{canon}"
    else:
        year = deadline[:4] if deadline and len(deadline) >= 4 else ""
        norm = re.sub(r"\s+", " ", f"{org}|{title}|{year}".strip().lower())
        key = f"meta:{norm}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    if text.lower() in {"rolling", "ongoing", "open", "tbd", "unknown", ""}:
        return None
    m = re.search(r"(\d{4}-\d{2}-\d{2})", text)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_feed_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CAIRO_TZ)
        return dt.astimezone(CAIRO_TZ)
    except Exception:
        pass
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CAIRO_TZ)
        return dt.astimezone(CAIRO_TZ)
    except Exception:
        return None


def _get_store():
    return rstore.get_store()


def load_history() -> dict[str, Any]:
    return _get_store().load_history()


def save_history(data: dict[str, Any]) -> None:
    _get_store().save_history(data)


def normalize_brief(raw_brief: Any, fallback: Any = None) -> dict[str, str]:
    """Normalize the 5-question Deep Event Brief (Zero-Click Context) schema."""
    src = raw_brief if isinstance(raw_brief, dict) else {}
    fb = fallback if isinstance(fallback, dict) else {}
    out: dict[str, str] = {}
    for k in BRIEF_KEYS:
        val = str(src.get(k) or fb.get(k) or "").strip()
        if val:
            out[k] = val
    return out


def brief_is_complete(brief: Any, min_fields: int = 4) -> bool:
    if not isinstance(brief, dict):
        return False
    return sum(1 for k in BRIEF_KEYS if str(brief.get(k) or "").strip()) >= min_fields


def eligibility_flags_are_complete(raw_flags: Any) -> bool:
    """Return True when eligibility_flags is populated (valid track + at least one explicit bool flag)."""
    if not isinstance(raw_flags, dict) or not raw_flags:
        return False
    track_val = str(raw_flags.get("track") or "").strip().lower()
    if track_val not in VALID_FLAG_TRACKS:
        return False
    return any(
        isinstance(raw_flags.get(k), bool)
        for k in ("undergrad", "fresh_grad", "requires_company", "is_online", "is_free")
    )


def compute_brief_coverage(opps: list[dict[str, Any]]) -> float:
    if not opps:
        return 0.0
    covered = sum(1 for o in opps if brief_is_complete(o.get("brief")))
    return round(100.0 * covered / len(opps), 1)


def normalize_eligibility_flags(raw_flags: Any, item: dict[str, Any] | None = None) -> dict[str, Any]:
    src = raw_flags if isinstance(raw_flags, dict) else {}
    rec = item or {}

    def _opt_bool(val: Any) -> bool | None:
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            low = val.strip().lower()
            if low in {"true", "yes", "1"}:
                return True
            if low in {"false", "no", "0"}:
                return False
        return None

    gov_raw = src.get("governorate")
    if isinstance(gov_raw, list):
        govs = [str(g).strip().lower() for g in gov_raw if str(g).strip()]
    elif isinstance(gov_raw, str) and gov_raw.strip():
        govs = [g.strip().lower() for g in gov_raw.split(",") if g.strip()]
    else:
        govs = []

    tier_raw = src.get("source_tier")
    tier: int | None = None
    if isinstance(tier_raw, int) and tier_raw in {1, 2, 3}:
        tier = tier_raw
    elif isinstance(tier_raw, str) and tier_raw.strip() in {"1", "2", "3"}:
        tier = int(tier_raw.strip())

    track_map = {"1": "hackathon", "2": "incubator", "3": "grant", "4": "grant", "5": "event"}
    raw_ft = str(src.get("track") or "").strip().lower()
    if raw_ft not in VALID_FLAG_TRACKS:
        raw_ft = track_map.get(str(rec.get("track") or "").strip(), "event")

    is_online = _opt_bool(src.get("is_online"))
    if is_online is None:
        loc_low = str(rec.get("location") or "").lower()
        if any(k in loc_low for k in ("أونلاين", "online", "remote", "virtual", "عالمي")):
            is_online = True

    return {
        "undergrad": _opt_bool(src.get("undergrad")),
        "fresh_grad": _opt_bool(src.get("fresh_grad")),
        "requires_company": _opt_bool(src.get("requires_company")),
        "governorate": govs,
        "is_online": is_online,
        "is_free": _opt_bool(src.get("is_free")),
        "source_tier": tier,
        "track": raw_ft,
    }


def validate_opportunity_schema(item: dict[str, Any]) -> list[str]:
    warnings_list: list[str] = []
    if not str(item.get("title") or "").strip():
        warnings_list.append("missing_title")
    if not str(item.get("url") or "").strip():
        warnings_list.append("missing_url")
    if not brief_is_complete(item.get("brief")):
        warnings_list.append("incomplete_brief")
    if not isinstance(item.get("eligibility_flags"), dict):
        warnings_list.append("missing_eligibility_flags")
    return warnings_list


def personal_filter(rec: dict[str, Any], profile: dict[str, Any] | None = None) -> tuple[str, str]:
    """Deterministic owner fit filter: routes low-fit (<40) to hidden and blocker items to near_miss."""
    raw_fit = rec.get("fit_score")
    fit_val: float | None = None
    if isinstance(raw_fit, (int, float)):
        fit_val = float(raw_fit)
    elif isinstance(raw_fit, str) and raw_fit.strip().isdigit():
        fit_val = float(raw_fit.strip())
    if fit_val is not None and fit_val < 40:
        return "hidden", "خارج النطاق"

    prof = profile if profile is not None else load_profile()
    owner = prof.get("owner") if isinstance(prof.get("owner"), dict) else {}
    has_company = bool(owner.get("has_registered_company", False))
    acad_status = str(owner.get("academic_status") or "undergrad").strip().lower()
    flags = rec.get("eligibility_flags") if isinstance(rec.get("eligibility_flags"), dict) else {}

    if not has_company and flags.get("requires_company") is True:
        return "near_miss", "شركة مسجلة"
    if acad_status == "undergrad" and flags.get("undergrad") is False and flags.get("fresh_grad") is True:
        return "near_miss", "خريجين فقط"
    if flags.get("is_free") is False and flags.get("track") not in {"internship", "grant"}:
        return "near_miss", "مدفوع"
    return "direct", ""


def compute_fit_score(item: dict[str, Any], profile: dict[str, Any] | None = None) -> int:
    raw_score = item.get("fit_score")
    if isinstance(raw_score, (int, float)) and 0 <= raw_score <= 100:
        return int(round(raw_score))
    if isinstance(raw_score, str) and raw_score.strip().isdigit():
        val = int(raw_score.strip())
        if 0 <= val <= 100:
            return val

    prof = profile if profile is not None else load_profile()
    score = 54
    text = " ".join(
        str(item.get(k, ""))
        for k in ("title", "org", "benefits", "why_it_fits", "eligibility_notes", "location", "stage_requirement")
    ).lower()

    boost_terms = [str(k).lower() for k in prof.get("boost_keywords", [])] or [
        "ai agent", "agentic", "multi-agent", "mcp", "rag", "llm", "generative ai",
        "saas", "b2b", "full-stack", "python", "وكيل", "وكلاء",
    ]
    exclude_terms = [str(k).lower() for k in prof.get("exclude_keywords", [])]

    boost_hits = sum(1 for t in boost_terms if t and t in text)
    excl_hits = sum(1 for t in exclude_terms if t and t in text)
    score += min(28, boost_hits * 5)
    score -= excl_hits * 20

    med_terms = [
        "ai", "artificial intelligence", "startup", "founder", "mvp", "incubator",
        "pre-incubation", "fintech", "cloud", "credits", "grant", "ذكاء اصطناعي", "ريادة",
    ]
    score += min(8, sum(1 for t in med_terms if t in text) * 2)

    loc = str(item.get("location", "")).lower()
    pref_cities = [str(c).lower() for c in prof.get("owner", {}).get("preferred_cities", ["القاهرة", "cairo"])]
    if any(c in loc for c in pref_cities):
        score += 7
    elif any(k in loc for k in ("مصر", "egypt")):
        score += 4

    elig = str(item.get("eligibility_level", ""))
    if "✅" in elig or "بالكامل" in elig:
        score += 6
    elif "⚠️" in elig or "شروط" in elig:
        score -= 4

    if item.get("track_fit") in {"mvp_b2b_saas", "mvp_ready"}:
        score += 4

    if parse_iso_date(item.get("deadline")) is None:
        score -= 6

    return max(25, min(99, score))


def build_calendar_url(item: dict[str, Any], deadline_str: str | None) -> str | None:
    dl = parse_iso_date(deadline_str)
    if dl is None:
        return None
    next_day = dl + timedelta(days=1)
    title = str(item.get("title", "")).strip()
    org = str(item.get("org", "")).strip()
    url = str(item.get("url", "")).strip()
    benefits = str(item.get("benefits", "")).strip()
    elig_notes = str(item.get("eligibility_notes", "")).strip()
    text = f"[Deadline] {title} - {org}" if org else f"[Deadline] {title}"
    detail_parts = []
    if url:
        detail_parts.append(f"رابط التقديم الرسمي: {url}")
    if benefits:
        detail_parts.append(f"المزايا: {benefits}")
    if elig_notes:
        detail_parts.append(f"ملاحظات الأهلية: {elig_notes}")
    params = urllib.parse.urlencode({
        "action": "TEMPLATE",
        "text": text,
        "dates": f"{dl.strftime('%Y%m%d')}/{next_day.strftime('%Y%m%d')}",
        "details": "\n".join(detail_parts),
    })
    return f"https://calendar.google.com/calendar/render?{params}"


def compute_badges(
    is_new: bool,
    deadline_str: str | None,
    today: date,
    deadline_changed: bool = False,
) -> tuple[list[str], int | None]:
    badges: list[str] = ["جديد اليوم 🔥" if is_new else "ما زال مفتوحاً"]
    dl = parse_iso_date(deadline_str)
    days_left: int | None = None
    if dl is not None:
        days_left = (dl - today).days
        if 0 <= days_left <= 7:
            badges.append("يقفل خلال أقل من 7 أيام ⏰")
    if deadline_changed:
        badges.append("تغيّر الموعد 📌")
    return badges, days_left


def _classify_tracked_worker(rec: dict[str, Any], legacy3: bool = False) -> str:
    """Assign a tracked opportunity to one of the active parallel worker domains."""
    loc = str(rec.get("location", "")).lower()
    url = str(rec.get("url", "")).lower()
    title = str(rec.get("title", "")).lower()
    track = str(rec.get("track", "")).strip()
    flags = rec.get("eligibility_flags") if isinstance(rec.get("eligibility_flags"), dict) else {}
    ft = str(flags.get("track") or "").lower()

    is_egypt_local = (
        ("مصر" in loc or "القاهرة" in loc or "الإسكندرية" in loc or ".eg" in url or "gdg" in url or "cairo" in url)
        and "أونلاين" not in loc
    )

    if legacy3:
        if is_egypt_local or track == "5":
            return "egypt"
        if track == "1":
            return "hackathons"
        return "founders"

    if ft == "internship" or "intern" in title or "تدريب" in title or "wuzzuf" in url:
        return "internships"
    if ft == "hackathon" or track == "1":
        return "hackathons"
    if ft == "incubator" or track == "2":
        return "incubators"
    if ft == "grant" or track in {"3", "4"}:
        return "grants"
    if ".edu.eg" in url or "iti.gov.eg" in url or "creativa.gov.eg" in url or "nti.sci.eg" in url:
        return "egypt_institutions"
    if is_egypt_local or track == "5" or ft in {"event", "course"}:
        return "egypt_events"
    return "grants"


# ===================== RSS / Atom Fetching =====================

def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def load_feeds(legacy3: bool = False) -> list[dict[str, Any]]:
    import radar_collectors as rc

    feeds_file = STATE_DIR / "feeds.json"
    raw_feeds: list[dict[str, Any]] = []
    if feeds_file.exists():
        try:
            cfg = json.loads(feeds_file.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                raw_feeds.extend(cfg.get("ecosystem_feeds") or [])
                raw_feeds.extend(cfg.get("google_alerts_feeds") or [])
        except Exception as exc:
            print(f"[warn] feeds.json unreadable ({exc}); using built-in defaults.", file=sys.stderr)
    if not raw_feeds:
        raw_feeds = [dict(f) for f in (ECOSYSTEM_FEEDS + GOOGLE_ALERTS_FEEDS)]

    out: list[dict[str, Any]] = []
    for f in raw_feeds:
        if not isinstance(f, dict):
            continue
        if f.get("enabled", True) is False:
            continue
        url = str(f.get("url") or "").strip()
        if not url:
            continue
        copy_f = dict(f)
        copy_f["worker"] = rc.resolve_worker(str(f.get("worker") or "founders"), legacy3=legacy3)
        copy_f["vertical"] = rc.resolve_vertical(copy_f)
        out.append(copy_f)
    return out


def parse_feed_xml(
    xml_bytes: bytes,
    feed_name: str,
    track_hint: str,
    worker: str,
    vertical: str = "tech",
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cleaned = xml_bytes.lstrip(b"\xef\xbb\xbf \t\r\n")
    idx = cleaned.find(b"<?xml")
    if 0 < idx < 200:
        cleaned = cleaned[idx:]
    root = ET.fromstring(cleaned)
    root_name = _local_tag(root.tag)

    if root_name in {"rss", "rdf"}:
        for node in root.iter():
            if _local_tag(node.tag) != "item":
                continue
            title = link = pub = desc = ""
            for child in node:
                cname = _local_tag(child.tag)
                text = (child.text or "").strip()
                if cname == "title" and not title:
                    title = strip_html(text)
                elif cname == "link" and not link:
                    link = text
                elif cname in {"pubdate", "date", "published"} and not pub:
                    pub = text
                elif cname in {"description", "encoded", "summary"} and not desc:
                    desc = strip_html(text)
            if title and link:
                items.append({
                    "source": feed_name,
                    "track_hint": track_hint,
                    "vertical": vertical,
                    "worker": worker,
                    "title": title,
                    "url": link,
                    "canonical_url": canonicalize_url(link),
                    "published_raw": pub,
                    "snippet": desc[:320],
                })
            if len(items) >= MAX_ITEMS_PER_FEED:
                break

    elif root_name == "feed":
        for node in root:
            if _local_tag(node.tag) != "entry":
                continue
            title = link = pub = desc = ""
            for child in node:
                cname = _local_tag(child.tag)
                if cname == "title" and not title:
                    title = strip_html(child.text or "")
                elif cname == "link":
                    href = (child.attrib.get("href") or "").strip()
                    rel = (child.attrib.get("rel") or "alternate").lower()
                    if href and (not link or rel == "alternate"):
                        link = href
                elif cname in {"published", "updated"} and not pub:
                    pub = (child.text or "").strip()
                elif cname in {"summary", "content"} and not desc:
                    desc = strip_html(child.text or "")
            if "google.com/url" in link:
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
                if "url" in qs and qs["url"]:
                    link = qs["url"][0]
            if title and link:
                items.append({
                    "source": feed_name,
                    "track_hint": track_hint,
                    "vertical": vertical,
                    "worker": worker,
                    "title": title,
                    "url": link,
                    "canonical_url": canonicalize_url(link),
                    "published_raw": pub,
                    "snippet": desc[:320],
                })
            if len(items) >= MAX_ITEMS_PER_FEED:
                break

    return items


def fetch_single_feed(feed: dict[str, str]) -> dict[str, Any]:
    header_profiles = [
        {
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
            "Cache-Control": "no-cache",
        },
        {
            "User-Agent": RSS_READER_UA,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
        },
    ]
    last_err: str | None = None
    for idx, headers in enumerate(header_profiles):
        req = urllib.request.Request(feed["url"], headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=FEED_TIMEOUT_SEC) as resp:
                raw = resp.read()
            parsed = parse_feed_xml(
                raw,
                feed["name"],
                feed.get("track_hint", "general"),
                feed.get("worker", "founders"),
                vertical=feed.get("vertical", "tech"),
            )
            return {
                "name": feed["name"],
                "url": feed["url"],
                "vertical": feed.get("vertical", "tech"),
                "worker": feed.get("worker", "founders"),
                "ok": True,
                "items": parsed,
                "error": None,
            }
        except Exception as exc:
            last_err = str(exc)
            if idx == 0:
                time.sleep(0.5)
    return {
        "name": feed["name"],
        "url": feed["url"],
        "vertical": feed.get("vertical", "tech"),
        "worker": feed.get("worker", "founders"),
        "ok": False,
        "items": [],
        "error": last_err,
    }


def check_opportunity_link(item: dict[str, Any]) -> dict[str, Any]:
    url = str(item.get("url", "")).strip()
    if not url:
        return {"ok": False, "http_status": None, "closed_hint": False, "error": "missing_url"}
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=HEALTH_TIMEOUT_SEC) as resp:
            status = getattr(resp, "status", 200)
            chunk = resp.read(24576).decode("utf-8", errors="ignore").lower()
            matched_closed = next((p for p in CLOSED_PAGE_PATTERNS if p in chunk), None)
            matched_waf = next((m for m in PREFETCH_BLOCK_MARKERS if m in chunk), None)
            if matched_waf and len(chunk) < 25_000:
                return {
                    "ok": False,
                    "http_status": status,
                    "closed_hint": False,
                    "closed_signal": None,
                    "blocked": True,
                    "block_reason": f"WAF / anti-bot challenge ({matched_waf})",
                    "final_url": resp.geturl(),
                    "error": "waf_blocked",
                }
            return {
                "ok": 200 <= status < 400,
                "http_status": status,
                "closed_hint": bool(matched_closed),
                "closed_signal": matched_closed,
                "blocked": False,
                "block_reason": "",
                "final_url": resp.geturl(),
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        is_blocked = exc.code in {401, 403, 429}
        return {
            "ok": False,
            "http_status": exc.code,
            "closed_hint": exc.code in {404, 410},
            "closed_signal": f"HTTP {exc.code}" if exc.code in {404, 410} else None,
            "blocked": is_blocked,
            "block_reason": f"HTTP {exc.code} Forbidden / Anti-Bot Protection" if is_blocked else "",
            "error": f"HTTP {exc.code}",
        }
    except Exception as exc:
        err_msg = str(exc)[:120]
        return {
            "ok": False,
            "http_status": None,
            "closed_hint": False,
            "closed_signal": None,
            "blocked": True,
            "block_reason": f"Request failed: {err_msg}",
            "error": err_msg,
        }


def keyword_hits(title: str, snippet: str, vertical: str = "tech") -> list[str]:
    return rr.get_rules(vertical).keyword_hits(title, snippet)


# ===================== Deterministic Candidate Detail Pre-Fetch =====================

def _is_prefetchable_url(url: str) -> bool:
    """Validate URL scheme/host/extension before deterministic pre-fetch (strict TLS, no loopback/login walls)."""
    raw = str(url or "").strip()
    if not raw:
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host == "localhost" or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        pass
    for skip_host in PREFETCH_SKIP_HOSTS:
        if host == skip_host or host.endswith("." + skip_host):
            return False
    path_low = (parsed.path or "").lower()
    if any(path_low.endswith(ext) for ext in PREFETCH_SKIP_EXTS):
        return False
    return True


def _extract_jsonld_summary(html_text: str, max_chars: int = 700) -> str:
    """Extract concise structured opportunity metadata from JSON-LD script blocks."""
    blocks = re.findall(
        r"<script\b[^>]*type=['\"]application/ld\+json['\"][^>]*>(.*?)</script>",
        html_text,
        flags=re.I | re.S,
    )
    if not blocks:
        return ""

    objs: list[dict[str, Any]] = []
    for raw_blk in blocks[:8]:
        txt = raw_blk.strip()
        if not txt:
            continue
        try:
            parsed = json.loads(txt)
        except Exception:
            continue
        stack: list[Any] = [parsed]
        while stack:
            cur = stack.pop()
            if isinstance(cur, list):
                stack.extend(cur)
            elif isinstance(cur, dict):
                if isinstance(cur.get("@graph"), list):
                    stack.extend(cur["@graph"])
                objs.append(cur)

    parts: list[str] = []
    for obj in objs:
        raw_t = obj.get("@type")
        types_list = raw_t if isinstance(raw_t, list) else ([raw_t] if raw_t else [])
        types_norm = {str(t).strip().lower() for t in types_list if t}
        has_dates = any(obj.get(k) for k in ("startDate", "endDate", "validThrough", "applicationDeadline"))
        if not (types_norm & PREFETCH_JSONLD_TYPES) and not has_dates:
            continue

        fields: list[str] = []
        if types_list:
            fields.append(f"type={','.join(str(t) for t in types_list[:2])}")
        for k in ("name", "title", "startDate", "endDate", "validThrough", "applicationDeadline", "employmentType"):
            val = obj.get(k)
            if isinstance(val, str) and val.strip():
                fields.append(f"{k}={strip_html(val)[:120]}")
        org = obj.get("organizer") or obj.get("hiringOrganization") or obj.get("provider")
        if isinstance(org, dict) and org.get("name"):
            fields.append(f"org={strip_html(str(org['name']))[:100]}")
        elif isinstance(org, str) and org.strip():
            fields.append(f"org={strip_html(org)[:100]}")
        loc = obj.get("location") or obj.get("jobLocation")
        if isinstance(loc, list) and loc:
            loc = loc[0]
        if isinstance(loc, dict):
            loc_name = loc.get("name")
            addr = loc.get("address")
            if isinstance(addr, dict):
                addr_parts = [str(addr.get(ak) or "").strip() for ak in ("addressLocality", "addressRegion", "addressCountry")]
                addr_str = ", ".join(p for p in addr_parts if p)
                loc_str = f"{loc_name} ({addr_str})" if loc_name and addr_str else (str(loc_name or addr_str))
            else:
                loc_str = str(loc_name or addr or "")
            if loc_str.strip():
                fields.append(f"loc={strip_html(loc_str)[:100]}")
        elif isinstance(loc, str) and loc.strip():
            fields.append(f"loc={strip_html(loc)[:100]}")
        offers = obj.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict) and (offers.get("price") is not None or offers.get("priceCurrency")):
            fields.append(f"price={offers.get('price', '')} {offers.get('priceCurrency', '')}".strip())
        desc = obj.get("description")
        if isinstance(desc, str) and desc.strip():
            fields.append(f"desc={strip_html(desc)[:240]}")

        if fields:
            parts.append(" | ".join(fields))
        if sum(len(p) for p in parts) >= max_chars:
            break

    if not parts:
        return ""
    joined = " ; ".join(parts)
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1].rstrip() + "…"
    return f"[JSON-LD] {joined}"


def _extract_meta_summary(html_text: str, max_chars: int = 400) -> str:
    """Extract compact title/description metadata from HTML <meta> and <title> tags."""
    wanted = {"description", "og:title", "og:description", "twitter:description"}
    meta_vals: list[str] = []
    seen_low: set[str] = set()

    title_m = re.search(r"<title\b[^>]*>(.*?)</title>", html_text, flags=re.I | re.S)
    if title_m:
        tval = strip_html(title_m.group(1))
        if tval:
            meta_vals.append(tval[:140])
            seen_low.add(tval.lower())

    for tag in re.findall(r"<meta\b[^>]{4,600}>", html_text, flags=re.I):
        key_m = re.search(r"(?:name|property)\s*=\s*['\"]([^'\"]+)['\"]", tag, flags=re.I)
        if not key_m or key_m.group(1).strip().lower() not in wanted:
            continue
        val_m = re.search(r"content\s*=\s*['\"]([^'\"]+)['\"]", tag, flags=re.I)
        if not val_m:
            continue
        cleaned = strip_html(val_m.group(1))
        if cleaned and cleaned.lower() not in seen_low:
            seen_low.add(cleaned.lower())
            meta_vals.append(cleaned[:240])

    if not meta_vals:
        return ""
    joined = " | ".join(meta_vals)
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1].rstrip() + "…"
    return f"[META] {joined}"


def extract_page_excerpt(html_text: str, max_chars: int = DEFAULT_PREFETCH_MAX_CHARS) -> str:
    """Deterministically extract a compact (~4.5KB) excerpt of JSON-LD + meta + visible body text."""
    if not html_text or not isinstance(html_text, str):
        return ""
    low_head = html_text[:6000].lower()
    if any(m in low_head for m in PREFETCH_BLOCK_MARKERS) and len(html_text) < 25_000:
        return ""

    jsonld_part = _extract_jsonld_summary(html_text, max_chars=min(650, max_chars // 2))
    meta_part = _extract_meta_summary(html_text, max_chars=min(350, max_chars // 3))

    base_clean = re.sub(
        r"<(script|style|noscript|svg|iframe|template)\b[^>]*>.*?</\1>",
        " ",
        html_text,
        flags=re.I | re.S,
    )
    stripped_chrome = re.sub(
        r"<(nav|footer|header|aside)\b[^>]*>.*?</\1>",
        " ",
        base_clean,
        flags=re.I | re.S,
    )
    body_txt = strip_html(stripped_chrome)
    if len(body_txt) < 120:
        body_txt = strip_html(base_clean)

    if any(m in body_txt[:1500].lower() for m in PREFETCH_BLOCK_MARKERS) and len(body_txt) < 800:
        return ""

    prefix_parts = [p for p in (jsonld_part, meta_part) if p]
    prefix = "\n".join(prefix_parts)
    remaining = max_chars - len(prefix) - (8 if prefix else 7)
    out_parts = list(prefix_parts)
    if body_txt and remaining > 80:
        clipped_body = body_txt[: remaining - 1].rstrip() + "…" if len(body_txt) > remaining else body_txt
        out_parts.append(f"[TEXT] {clipped_body}")

    excerpt = "\n".join(out_parts).strip()
    if len(excerpt) > max_chars:
        excerpt = excerpt[: max_chars - 1].rstrip() + "…"
    return excerpt


def _encode_fetch_url(url: str) -> str:
    """Safely IDNA-encode hostname and percent-encode non-ASCII path/query/fragment for urllib."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = parsed.hostname or ""
        if not host:
            return ""
        try:
            ascii_host = host.encode("ascii").decode("ascii")
        except UnicodeEncodeError:
            ascii_host = host.encode("idna").decode("ascii")
        if ":" in ascii_host and not ascii_host.startswith("["):
            ascii_host = f"[{ascii_host}]"
        userinfo = ""
        if parsed.username is not None:
            u = urllib.parse.quote(parsed.username, safe="%-._~!$&'()*+,;=")
            if parsed.password is not None:
                p = urllib.parse.quote(parsed.password, safe="%-._~!$&'()*+,;=")
                userinfo = f"{u}:{p}@"
            else:
                userinfo = f"{u}@"
        port = f":{parsed.port}" if parsed.port is not None else ""
        netloc = f"{userinfo}{ascii_host}{port}"
        path = urllib.parse.quote(parsed.path or "", safe="/:@!$&'()*+,;=-._~%")
        query = urllib.parse.quote(parsed.query or "", safe="=&+:;/?@!$'()*,-._~%")
        fragment = urllib.parse.quote(parsed.fragment or "", safe="/?:@!$&'()*+,;=-._~%")
        return urllib.parse.urlunsplit((parsed.scheme, netloc, path, query, fragment))
    except Exception:
        return ""


def prefetch_candidate_page_status(
    url: str,
    timeout: int = DEFAULT_PREFETCH_TIMEOUT_SEC,
    max_bytes: int = DEFAULT_PREFETCH_MAX_BYTES,
    max_chars: int = DEFAULT_PREFETCH_MAX_CHARS,
) -> dict[str, Any]:
    """Fetch a candidate detail page safely, returning structured status + UNVERIFIED_BLOCKED details on 403/WAF/timeout."""
    if not _is_prefetchable_url(url):
        return {"ok": False, "http_status": None, "blocked": True, "block_reason": "Skipped non-prefetchable or login-walled URL", "excerpt": ""}
    safe_url = _encode_fetch_url(url)
    if not safe_url or not _is_prefetchable_url(safe_url):
        return {"ok": False, "http_status": None, "blocked": True, "block_reason": "Invalid or unsafe URL", "excerpt": ""}
    req = urllib.request.Request(
        safe_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            if status < 200 or status >= 400:
                return {"ok": False, "http_status": status, "blocked": status in {401, 403, 429}, "block_reason": f"HTTP {status}", "excerpt": ""}
            final_url = str(resp.geturl() or url)
            if not _is_prefetchable_url(final_url):
                return {"ok": False, "http_status": status, "blocked": True, "block_reason": "Redirected to login/blocked host", "excerpt": ""}
            final_path_low = urllib.parse.urlparse(final_url).path.lower()
            if any(tok in final_path_low for tok in ("/login", "/signin", "/sign-in", "/checkpoint/")):
                return {"ok": False, "http_status": status, "blocked": True, "block_reason": "Login wall redirect", "excerpt": ""}
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if ctype and not any(t in ctype for t in ("text/", "html", "xml", "json")):
                return {"ok": False, "http_status": status, "blocked": False, "block_reason": f"Non-text content ({ctype[:40]})", "excerpt": ""}
            raw = resp.read(max_bytes)
            if not raw:
                return {"ok": False, "http_status": status, "blocked": False, "block_reason": "Empty response body", "excerpt": ""}
            text = raw.decode("utf-8", errors="ignore")
            low_head = text[:6000].lower()
            matched_waf = next((m for m in PREFETCH_BLOCK_MARKERS if m in low_head), None)
            if matched_waf and len(text) < 25_000:
                return {"ok": False, "http_status": status, "blocked": True, "block_reason": f"WAF / anti-bot challenge ({matched_waf})", "excerpt": ""}
            excerpt = extract_page_excerpt(text, max_chars=max_chars)
            return {"ok": bool(excerpt), "http_status": status, "blocked": False, "block_reason": "", "excerpt": excerpt}
    except urllib.error.HTTPError as exc:
        is_blocked = exc.code in {401, 403, 429}
        reason = f"HTTP {exc.code} Forbidden / Anti-Bot Protection" if is_blocked else f"HTTP {exc.code}"
        return {"ok": False, "http_status": exc.code, "blocked": is_blocked, "block_reason": reason, "excerpt": ""}
    except TimeoutError:
        return {"ok": False, "http_status": None, "blocked": True, "block_reason": f"Request timed out after {timeout}s", "excerpt": ""}
    except Exception as exc:
        return {"ok": False, "http_status": None, "blocked": True, "block_reason": f"Fetch error: {str(exc)[:100]}", "excerpt": ""}


def prefetch_candidate_page(
    url: str,
    timeout: int = DEFAULT_PREFETCH_TIMEOUT_SEC,
    max_bytes: int = DEFAULT_PREFETCH_MAX_BYTES,
    max_chars: int = DEFAULT_PREFETCH_MAX_CHARS,
) -> str:
    """Fetch a single candidate detail page safely (strict TLS, bounded size/timeout) and return page_excerpt."""
    return str(prefetch_candidate_page_status(url, timeout=timeout, max_bytes=max_bytes, max_chars=max_chars).get("excerpt") or "")


def prefetch_candidate_pages(
    urls: list[str],
    timeout: int | None = None,
    max_bytes: int = DEFAULT_PREFETCH_MAX_BYTES,
    max_chars: int = DEFAULT_PREFETCH_MAX_CHARS,
    max_workers: int = 12,
) -> dict[str, str]:
    """Concurrently pre-fetch unique candidate URLs -> {url: page_excerpt}."""
    if timeout is None:
        raw_t = os.environ.get("RADAR_PREFETCH_TIMEOUT", "").strip()
        try:
            timeout = max(2, min(15, int(raw_t))) if raw_t else DEFAULT_PREFETCH_TIMEOUT_SEC
        except ValueError:
            timeout = DEFAULT_PREFETCH_TIMEOUT_SEC

    unique_urls = list(dict.fromkeys(str(u).strip() for u in urls if str(u or "").strip()))
    if not unique_urls:
        return {}
    out: dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(unique_urls))) as pool:
        futs = {
            pool.submit(
                prefetch_candidate_page,
                u,
                timeout=timeout,
                max_bytes=max_bytes,
                max_chars=max_chars,
            ): u
            for u in unique_urls
        }
        for fut, u in futs.items():
            try:
                out[u] = fut.result()
            except Exception:
                out[u] = ""
    return out


# ===================== Commands =====================

def cmd_pre(args: argparse.Namespace) -> int:
    import radar_collectors as rc

    rstore.load_env_files()
    now = now_cairo()
    today = now.date()
    today_str = today.isoformat()
    timestamp_str = now.strftime("%Y-%m-%d_%H-%M")
    cutoff = now - timedelta(days=args.days)

    profile = load_profile()
    excl_kw = [str(k).lower() for k in profile.get("exclude_keywords", []) if k]

    active_workers, is_legacy3 = get_active_workers()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    for stale_slice in WORK_DIR.glob("slice_*.json"):
        try:
            stale_slice.unlink()
        except OSError:
            pass

    store = _get_store()
    if store.backend_name == "pg":
        try:
            reconciled = store.sync_from_json()
            if reconciled:
                print(f"[info] Reconciled {reconciled} offline user state update(s) from JSON -> Postgres.")
        except Exception as exc:
            print(f"[warn] sync_from_json skipped: {exc}", file=sys.stderr)

    history = store.load_history()
    opps: dict[str, dict[str, Any]] = history.get("opportunities", {})

    tracked_urgent: list[dict[str, Any]] = []
    tracked_open: list[dict[str, Any]] = []
    known_rejected: list[dict[str, Any]] = []
    recheck_due: list[dict[str, Any]] = []
    tracked_urls: set[str] = set()
    expired_now = 0

    for opp_id, rec in opps.items():
        canon = canonicalize_url(rec.get("url", ""))
        if canon and not is_root_only_url(canon):
            tracked_urls.add(canon)

        status = rec.get("status", "open")

        if status == "rejected":
            recheck_dt = parse_iso_date(rec.get("recheck_after"))
            rej_dt = parse_iso_date(rec.get("rejected_on") or rec.get("last_seen") or rec.get("first_seen"))
            if recheck_dt is not None and recheck_dt <= today:
                recheck_due.append({
                    "id": opp_id,
                    "title": rec.get("title", ""),
                    "org": rec.get("org", ""),
                    "url": rec.get("url", ""),
                    "worker": _classify_tracked_worker(rec, legacy3=is_legacy3),
                    "previous_reason": rec.get("rejection_reason", ""),
                    "recheck_after": rec.get("recheck_after", ""),
                })
            elif rej_dt is None or (today - rej_dt).days <= REJECTION_MEMORY_DAYS:
                known_rejected.append({
                    "id": opp_id,
                    "title": rec.get("title", ""),
                    "org": rec.get("org", ""),
                    "url": rec.get("url", ""),
                    "reason": rec.get("rejection_reason", "استُبعد سابقاً في فحص الشروط"),
                    "rejected_on": rec.get("rejected_on", rec.get("last_seen", "")),
                    "recheck_after": rec.get("recheck_after", ""),
                })
            continue

        dl = parse_iso_date(rec.get("deadline"))
        if dl is not None and dl < today:
            if status != "expired":
                rec["status"] = "expired"
                expired_now += 1
            continue

        if status in {"expired", "closed"}:
            continue

        days_left = (dl - today).days if dl is not None else None
        summary = {
            "id": opp_id,
            "title": rec.get("title", ""),
            "org": rec.get("org", ""),
            "url": rec.get("url", ""),
            "deadline": rec.get("deadline", "rolling"),
            "days_left": days_left,
            "track": rec.get("track", ""),
            "track_fit": rec.get("track_fit", ""),
            "worker": _classify_tracked_worker(rec, legacy3=is_legacy3),
            "fit_score": compute_fit_score(rec, profile=profile),
            "user_status": rec.get("user_status", "none"),
            "first_seen": rec.get("first_seen", ""),
            "badges": compute_badges(False, rec.get("deadline"), today)[0],
        }
        if days_left is not None and 0 <= days_left <= 7:
            tracked_urgent.append(summary)
        else:
            tracked_open.append(summary)

    tracked_urgent.sort(key=lambda x: x["days_left"] if x["days_left"] is not None else 999)
    if expired_now > 0:
        save_history(history)

    # Parallel lightweight link health check on all tracked open items (time-bound + rolling)
    link_alerts: list[dict[str, Any]] = []
    if not args.no_health_check:
        to_check = list(tracked_urgent) + list(tracked_open)
        if to_check:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(to_check))) as pool:
                checks = list(pool.map(check_opportunity_link, to_check))
            for item, chk in zip(to_check, checks):
                item["link_check"] = chk
                if chk.get("closed_hint") or (chk.get("http_status") in {404, 410}):
                    link_alerts.append({
                        "id": item["id"],
                        "title": item["title"],
                        "url": item["url"],
                        "http_status": chk.get("http_status"),
                        "closed_signal": chk.get("closed_signal"),
                    })

    all_feeds = load_feeds(legacy3=is_legacy3)
    feeds_ok: list[str] = []
    feeds_failed: list[dict[str, str]] = []
    feeds_skipped: list[dict[str, str]] = []
    source_health: list[dict[str, Any]] = []
    rss_candidates: list[dict[str, Any]] = []
    seen_in_batch: set[str] = set()

    if not args.no_rss:
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            f_rss = [pool.submit(fetch_single_feed, feed) for feed in all_feeds]
            f_devpost = pool.submit(rc.fetch_devpost_expanded, canonicalize_url, excl_kw)
            f_gdg = pool.submit(rc.fetch_gdg_egypt_api, canonicalize_url)
            f_mlh = pool.submit(rc.fetch_mlh_events, canonicalize_url)
            f_portals = None if args.no_portals else pool.submit(rc.fetch_egypt_portals, canonicalize_url, excl_kw)
            f_tg = pool.submit(rc.fetch_telegram_channels, canonicalize_url, args.days, excl_kw)

            results = [f.result() for f in f_rss]
            results.append(f_devpost.result())
            results.append(f_gdg.result())
            results.append(f_mlh.result())
            if f_portals is not None:
                results.extend(f_portals.result())
            results.extend(f_tg.result())

        structured_hints = {
            "hackathon_api", "egypt_event", "egypt_university",
            "egypt_incubator", "egypt_community", "telegram_channel", "internships",
        }

        for res in results:
            if not res["ok"]:
                if res.get("skipped") or res.get("optional"):
                    feeds_skipped.append({"name": res["name"], "url": res["url"], "error": res.get("error") or "optional"})
                    source_health.append({
                        "name": res["name"],
                        "url": res["url"],
                        "vertical": res.get("vertical", "tech"),
                        "worker": rc.resolve_worker(res.get("worker"), legacy3=is_legacy3),
                        "status": "optional_skipped",
                        "raw_count": 0,
                        "fresh_count": 0,
                        "changed": False,
                        "error": res.get("error"),
                        "renderer": res.get("renderer", "http"),
                    })
                else:
                    feeds_failed.append({"name": res["name"], "url": res["url"], "error": res.get("error")})
                    source_health.append({
                        "name": res["name"],
                        "url": res["url"],
                        "vertical": res.get("vertical", "tech"),
                        "worker": rc.resolve_worker(res.get("worker"), legacy3=is_legacy3),
                        "status": "failed",
                        "raw_count": 0,
                        "fresh_count": 0,
                        "changed": False,
                        "error": res.get("error"),
                        "renderer": res.get("renderer", "http"),
                    })
                continue
            feeds_ok.append(res["name"])
            raw_count = len(res.get("items", []))
            fresh_count = 0

            for item in res["items"]:
                if rc.is_portal_noise_url(item.get("url", ""), item.get("title", "")):
                    continue
                canon = canonicalize_url(item.get("url", "")) or item.get("canonical_url", "")
                if not canon or canon in tracked_urls or canon in seen_in_batch:
                    continue
                if "devpost.com/software/" in canon:
                    continue

                blob = f"{item.get('title', '')} {item.get('snippet', '')}".lower()
                if excl_kw and any(ex in blob for ex in excl_kw):
                    continue

                hint = item.get("track_hint", "general")
                if hint in structured_hints:
                    seen_in_batch.add(canon)
                    fresh_count += 1
                    rss_candidates.append({
                        "source": item["source"],
                        "track_hint": hint,
                        "vertical": item.get("vertical", res.get("vertical", "tech")),
                        "worker": rc.resolve_worker(item.get("worker", "founders"), legacy3=is_legacy3),
                        "title": item["title"],
                        "url": item["url"],
                        "published_cairo": item.get("published_raw", ""),
                        "matched_keywords": [hint],
                        "snippet": item["snippet"],
                        "changed_portal": bool(res.get("changed", False)),
                    })
                    continue

                pub_dt = parse_feed_datetime(item.get("published_raw"))
                if pub_dt is not None and pub_dt < cutoff:
                    continue

                vertical = str(item.get("vertical") or res.get("vertical") or "tech")
                ruleset = rr.get_rules(vertical)
                hits = ruleset.keyword_hits(item["title"], item["snippet"])
                if not hits and hint != "alert":
                    continue

                # For general startup news RSS feeds (Wamda, MENAbytes, WAYA, Entrepreneur ME),
                # strip pure funding-round / M&A / corporate PR news unless it explicitly announces an open call/program
                if hint == "startup_ecosystem" or ruleset.require_actionable:
                    title_str = item.get("title", "")
                    is_news_noise = ruleset.is_news_noise(f"{title_str} {item.get('snippet', '')}")
                    has_call = ruleset.has_actionable_call(title_str)
                    if is_news_noise and not re.search(r"(apply\s+now|applications?\s+open|call\s+for|باب\s+التقديم)", blob, re.I):
                        continue
                    if not has_call:
                        continue

                seen_in_batch.add(canon)
                fresh_count += 1
                rss_candidates.append({
                    "source": item["source"],
                    "track_hint": hint,
                    "vertical": vertical,
                    "worker": rc.resolve_worker(item.get("worker", "founders"), legacy3=is_legacy3),
                    "title": item["title"],
                    "url": item["url"],
                    "published_cairo": pub_dt.isoformat() if pub_dt else item.get("published_raw", ""),
                    "matched_keywords": hits[:6],
                    "snippet": item["snippet"],
                })

            source_health.append({
                "name": res["name"],
                "url": res["url"],
                "vertical": res.get("vertical", "tech"),
                "worker": rc.resolve_worker(res.get("worker"), legacy3=is_legacy3),
                "status": "ok" if raw_count > 0 else "ok_empty",
                "raw_count": raw_count,
                "fresh_count": fresh_count,
                "changed": bool(res.get("changed", False)),
                "error": None,
                "renderer": res.get("renderer", "http"),
            })

    # Inject approved Scout Bot submissions (when Postgres store has any)
    try:
        scout_cands = store.get_approved_scout_candidates()
        for sc in scout_cands:
            sc_worker = rc.resolve_worker(sc.get("worker"), legacy3=is_legacy3)
            sc["worker"] = sc_worker
            rss_candidates.append(sc)
    except Exception:
        pass

    # Pre-partition slices for active parallel workers (Scouts first, then per-source round-robin
    # preserving intra-source priority rank, then capped at max_per_worker).
    max_per_worker = get_max_candidates_per_worker()
    max_backfill = get_max_backfill_per_worker()
    worker_slices: dict[str, dict[str, Any]] = {}
    worker_candidates_dropped: dict[str, int] = {}
    approved_scout_ids: list[int] = []
    approved_scout_workers: dict[str, str] = {}
    slice_files: dict[str, str] = {}
    verified_tracked_ids: list[str] = []
    known_rejected_urls = list(dict.fromkeys(
        str(r.get("url", "")).strip() for r in known_rejected if str(r.get("url", "")).strip()
    ))

    selected_by_worker: dict[str, tuple[list[dict[str, Any]], int]] = {}
    all_selected_urls: list[str] = []
    for wname in active_workers:
        raw_wcands = [c for c in rss_candidates if c.get("worker") == wname]
        # Cap AFTER Scout-first + per-source round-robin ranking. Dropped candidates are simply
        # omitted from this slice; nothing is persisted for them, so they reappear next run.
        wcands, dropped_cnt = select_worker_candidates(raw_wcands, max_per_worker)
        selected_by_worker[wname] = (wcands, dropped_cnt)
        worker_candidates_dropped[wname] = dropped_cnt
        for c in wcands:
            if c.get("scout_id"):
                approved_scout_ids.append(int(c["scout_id"]))
                approved_scout_workers[str(int(c["scout_id"]))] = wname
            u = str(c.get("url") or "").strip()
            if u:
                all_selected_urls.append(u)

    # Deterministic detail-page pre-fetch ONLY for selected slice candidates (keeps digest compact)
    prefetch_enabled = (
        not bool(getattr(args, "no_prefetch", False))
        and os.environ.get("RADAR_PREFETCH_PAGES", "1").strip().lower() not in {"0", "false", "no", "off"}
    )
    prefetch_t0 = time.monotonic()
    prefetched_excerpts: dict[str, str] = (
        prefetch_candidate_pages(all_selected_urls) if (prefetch_enabled and all_selected_urls) else {}
    )
    prefetch_duration_s = round(time.monotonic() - prefetch_t0, 2)
    prefetched_ok_total = sum(1 for v in prefetched_excerpts.values() if v)
    total_healthy_skipped = 0
    total_backfill_deferred = 0

    for wname in active_workers:
        wcands, dropped_cnt = selected_by_worker[wname]
        w_tracked_urgent = [x for x in tracked_urgent if x.get("worker") == wname]
        w_tracked_open = [x for x in tracked_open if x.get("worker") == wname]
        worker_slices[wname] = {
            "tracked_urgent": w_tracked_urgent,
            "tracked_open": w_tracked_open,
            "unseen_candidates": wcands,
        }

        # Filter healthy tracked items out of the LLM slice; keep link_alerts and a bounded backfill batch
        slice_tracked_urgent: list[dict[str, Any]] = []
        slice_tracked_open: list[dict[str, Any]] = []
        worker_verified_ids: list[str] = []
        backfill_sent = 0
        backfill_deferred = 0
        healthy_skipped = 0

        for is_urg, group in ((True, w_tracked_urgent), (False, w_tracked_open)):
            dest = slice_tracked_urgent if is_urg else slice_tracked_open
            for x in group:
                rec = opps.get(x["id"])
                chk = x.get("link_check")
                link_passed = isinstance(chk, dict) and chk.get("ok") is True and chk.get("closed_hint") is False
                has_complete_meta = (
                    isinstance(rec, dict)
                    and brief_is_complete(rec.get("brief"))
                    and eligibility_flags_are_complete(rec.get("eligibility_flags"))
                )
                if link_passed and has_complete_meta:
                    worker_verified_ids.append(x["id"])
                    healthy_skipped += 1
                    continue
                if link_passed and not has_complete_meta:
                    if max_backfill == 0 or backfill_sent < max_backfill:
                        enriched_tr = _enrich_slice_tracked(x, rec)
                        enriched_tr["needs_backfill"] = True
                        dest.append(enriched_tr)
                        backfill_sent += 1
                    else:
                        worker_verified_ids.append(x["id"])
                        backfill_deferred += 1
                    continue
                dest.append(_enrich_slice_tracked(x, rec))

        verified_tracked_ids.extend(worker_verified_ids)
        total_healthy_skipped += healthy_skipped
        total_backfill_deferred += backfill_deferred

        slice_cands: list[dict[str, Any]] = []
        w_prefetched_ok = 0
        for c in wcands:
            c_copy = dict(c)
            ex = prefetched_excerpts.get(str(c.get("url") or "").strip(), "")
            c_copy["page_excerpt"] = ex
            if ex:
                w_prefetched_ok += 1
            slice_cands.append(c_copy)

        w_tracked_ids = {x["id"] for x in w_tracked_urgent} | {x["id"] for x in w_tracked_open}
        slice_payload = {
            "run_meta": {
                "radar_version": RADAR_VERSION,
                "worker": wname,
                "today_cairo": today_str,
                "timestamp_cairo": timestamp_str,
                "lookback_days": args.days,
                "max_candidates_per_worker": max_per_worker,
                "candidates_in_slice": len(slice_cands),
                "candidates_deferred": dropped_cnt,
                "prefetched_excerpts": w_prefetched_ok,
                "tracked_skipped_healthy": healthy_skipped,
                "backfill_sent": backfill_sent,
                "backfill_deferred": backfill_deferred,
                "verified_tracked_ids": worker_verified_ids,
            },
            "tracked_urgent": slice_tracked_urgent,
            "tracked_open": slice_tracked_open,
            "link_alerts": [la for la in link_alerts if la.get("id") in w_tracked_ids],
            "recheck_due": [rc_item for rc_item in recheck_due if rc_item.get("worker", wname) == wname],
            "known_rejected_urls": known_rejected_urls,
            "unseen_candidates": slice_cands,
        }
        slice_path = WORK_DIR / f"slice_{wname}.json"
        slice_path.write_text(json.dumps(slice_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        slice_files[wname] = str(slice_path)

    verified_tracked_ids = list(dict.fromkeys(verified_tracked_ids))

    digest = {
        "run_meta": {
            "radar_version": RADAR_VERSION,
            "today_cairo": today_str,
            "timestamp_cairo": timestamp_str,
            "lookback_days": args.days,
            "storage_backend": store.backend_name,
            "active_workers": list(active_workers),
            "slice_files": slice_files,
            "approved_scout_ids": approved_scout_ids,
            "approved_scout_workers": approved_scout_workers,
            "max_candidates_per_worker": max_per_worker,
            "max_backfill_per_worker": max_backfill,
            "verified_tracked_ids": verified_tracked_ids,
            "tracked_skipped_healthy_count": total_healthy_skipped,
            "backfill_deferred_count": total_backfill_deferred,
            "prefetched_pages_ok": prefetched_ok_total,
            "prefetched_pages_total": len(prefetched_excerpts),
            "prefetch_duration_s": prefetch_duration_s,
            "worker_candidates_dropped": worker_candidates_dropped,
            "history_file": str(HISTORY_FILE),
            "profile_file": str(PROFILE_FILE),
            "suggested_report_path": str(DESKTOP_DIR / f"Egypt_Opportunity_Radar_{timestamp_str}.html"),
            "feeds_ok": feeds_ok,
            "feeds_failed": feeds_failed,
            "feeds_skipped": feeds_skipped,
            "source_health": source_health,
            "newly_expired_count": expired_now,
            "link_alerts_count": len(link_alerts),
            "worker_candidate_counts": {k: len(v["unseen_candidates"]) for k, v in worker_slices.items()},
        },
        "verified_tracked_ids": verified_tracked_ids,
        "tracked_urgent_lt_7d": tracked_urgent,
        "tracked_still_open": tracked_open,
        "link_alerts": link_alerts,
        "known_rejected": known_rejected,
        "recheck_due": recheck_due,
        "rss_unseen_candidates": rss_candidates,
        "worker_slices": worker_slices,
    }

    DIGEST_FILE.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")

    wcounts = digest["run_meta"]["worker_candidate_counts"]
    skipped_str = f" | Optional Playwright skipped: {len(feeds_skipped)}" if feeds_skipped else ""
    shard_str = " | ".join(f"{k}: {v}" for k, v in wcounts.items())
    dropped_map = digest["run_meta"]["worker_candidates_dropped"]
    cap_total = sum(dropped_map.values())
    cap_str = (
        f"\n  - Candidate cap {max_per_worker}/worker: deferred {cap_total} to next run (not marked seen) -> "
        + " | ".join(f"{k}: {v}" for k, v in dropped_map.items() if v)
        if cap_total
        else ""
    )
    print(
        f"[OK] Pre-step v{RADAR_VERSION} complete ({timestamp_str} Africa/Cairo, store={store.backend_name})\n"
        f"  - Digest saved: {DIGEST_FILE} (+ {len(slice_files)} per-worker slices in {WORK_DIR})\n"
        f"  - Suggested HTML output: {digest['run_meta']['suggested_report_path']}\n"
        f"  - Tracked urgent (<7d): {len(tracked_urgent)} | Tracked still open: {len(tracked_open)} | Verified-skipped: {len(verified_tracked_ids)} (healthy: {total_healthy_skipped}, backfill_deferred: {total_backfill_deferred}) | Auto-expired: {expired_now}\n"
        f"  - Link alerts: {len(link_alerts)} | Known rejected (skip): {len(known_rejected)} | Recheck due: {len(recheck_due)}\n"
        f"  - Sources OK: {len(feeds_ok)} | Failed: {len(feeds_failed)}{skipped_str} | Total fresh unseen candidates: {len(rss_candidates)}\n"
        f"  - Detail pre-fetch: {prefetched_ok_total}/{len(prefetched_excerpts)} excerpts extracted ({prefetch_duration_s:.2f}s)\n"
        f"  - Sharded by worker -> {shard_str}{cap_str}"
    )
    return 0


def _read_merge_payload(path_str: str) -> dict[str, Any]:
    raw_text = sys.stdin.read() if path_str == "-" else Path(path_str).read_text(encoding="utf-8")
    payload = json.loads(raw_text)
    if isinstance(payload, list):
        return {"opportunities": payload, "rejected_today": [], "near_miss_today": [], "top_picks": [], "sources_checked": []}
    if isinstance(payload, dict):
        return {
            "opportunities": payload.get("opportunities", []) or [],
            "rejected_today": payload.get("rejected_today", []) or [],
            "near_miss_today": payload.get("near_miss_today", []) or [],
            "top_picks": payload.get("top_picks", []) or [],
            "sources_checked": payload.get("sources_checked", []) or [],
            "editorial_note": str(payload.get("editorial_note", "") or ""),
        }
    raise ValueError(f"Invalid JSON payload in {path_str}")


def _jaccard_sim(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9\u0600-\u06ff]{3,}", (a or "").lower()))
    tb = set(re.findall(r"[a-z0-9\u0600-\u06ff]{3,}", (b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


_ORG_GENERIC_TOKENS = frozenset({
    "the", "and", "for", "with", "campus", "chapter", "club", "community",
    "team", "hub", "group", "network", "egypt", "official", "org", "com",
    "net", "edu", "center", "centre", "program", "programme",
})


def _norm_org_key(item: dict[str, Any]) -> str:
    org = re.sub(r"[^a-z0-9\u0600-\u06ff]+", "", str(item.get("org") or "").lower())
    if org:
        return org
    try:
        host = urllib.parse.urlsplit(str(item.get("url") or "")).netloc.lower()
        return host.removeprefix("www.")
    except Exception:
        return ""


def _org_anchor_tokens(item: dict[str, Any]) -> set[str]:
    text = f"{item.get('org') or ''} {item.get('title') or ''}".lower()
    raw = re.findall(r"[a-z0-9]{3,}|[\u0600-\u06ff]{3,}", text)
    return {t for t in raw if t not in _ORG_GENERIC_TOKENS}


def _strip_title_parenthetical(title: str) -> str:
    s = re.sub(r"\s+", " ", (title or "").strip())
    stripped = re.sub(r"\s*(?:\([^)]{3,}\)|\[[^\]]{3,}\])\s*$", "", s).strip()
    if len(stripped) >= 15 and len(stripped.split()) >= 3:
        return stripped
    return s


def _deadline_month(dl_raw: Any) -> str:
    dl = parse_iso_date(str(dl_raw or ""))
    return dl.strftime("%Y-%m") if dl else ""


def cmd_stage2_prep(args: argparse.Namespace) -> int:
    import radar_embed as remb  # type: ignore

    profile = load_profile()
    items_with_ids: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for inp in args.input:
        if inp != "-" and not Path(inp).exists():
            continue
        try:
            part = _read_merge_payload(inp)
        except Exception as exc:
            print(f"[warn] stage2-prep skipping {inp}: {exc}", file=sys.stderr)
            continue
        for raw in part["opportunities"]:
            if not isinstance(raw, dict):
                continue
            url = str(raw.get("url", "")).strip()
            org = str(raw.get("org", "")).strip()
            title = str(raw.get("title", "")).strip()
            dl = str(raw.get("deadline", "")).strip() or "rolling"
            if not title and not url:
                continue
            oid = str(raw.get("id") or make_opportunity_id(url=url, org=org, title=title, deadline=dl))
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
            brief = normalize_brief(raw.get("brief"))
            flags = normalize_eligibility_flags(raw.get("eligibility_flags"), raw)
            fit = compute_fit_score(raw, profile=profile)
            bucket, blocker = personal_filter({"eligibility_flags": flags, "fit_score": fit}, profile=profile)
            items_with_ids.append({
                "id": oid,
                "title": title,
                "org": org,
                "url": url,
                "canonical_url": canonicalize_url(url),
                "deadline": dl,
                "location": str(raw.get("location") or ""),
                "track": str(raw.get("track") or ""),
                "fit_score": fit,
                "owner_fit_bucket": bucket,
                "owner_blocker_tag": blocker,
                "eligibility_flags": flags,
                "brief": brief,
                "brief_complete": brief_is_complete(brief),
                "needs_review": bool(raw.get("needs_review", False)),
                "ambiguity_reason": str(raw.get("ambiguity_reason") or ""),
                "why_it_fits": str(raw.get("why_it_fits") or ""),
            })

    brief_cov = compute_brief_coverage(items_with_ids)

    vecs: list[list[float]] = []
    use_emb = False
    if items_with_ids and remb.is_available():
        try:
            vecs = remb.embed_texts([remb.opportunity_embed_text(it) for it in items_with_ids])
            use_emb = len(vecs) == len(items_with_ids)
        except Exception:
            use_emb = False

    n = len(items_with_ids)
    parent = list(range(n))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    def _has_distinct_same_host_path(url_a: str, url_b: str) -> bool:
        pa, pb = urllib.parse.urlparse(url_a), urllib.parse.urlparse(url_b)
        ha, hb = (pa.hostname or "").lower(), (pb.hostname or "").lower()
        path_a, path_b = pa.path.rstrip("/"), pb.path.rstrip("/")
        return bool(ha and ha == hb and path_a and path_b and path_a != path_b)

    for i in range(n):
        it_i = items_with_ids[i]
        org_i = _norm_org_key(it_i)
        mon_i = _deadline_month(it_i["deadline"])
        for j in range(i + 1, n):
            it_j = items_with_ids[j]
            org_j = _norm_org_key(it_j)
            mon_j = _deadline_month(it_j["deadline"])
            same_org = bool(org_i) and org_i == org_j
            same_mon = bool(mon_i) and mon_i == mon_j
            if not (same_org or same_mon):
                continue
            title_jac = _jaccard_sim(it_i["title"], it_j["title"])
            # Guard: never cluster distinct role/job URLs on the same host when titles diverge
            if _has_distinct_same_host_path(it_i["canonical_url"], it_j["canonical_url"]) and title_jac < 0.75:
                continue
            both_rolling = not mon_i and not mon_j
            if both_rolling and title_jac < 0.65:
                continue
            if use_emb:
                if remb.cosine_similarity(vecs[i], vecs[j]) >= 0.94:
                    _union(i, j)
            elif title_jac >= 0.70:
                _union(i, j)

    groups: dict[int, list[dict[str, Any]]] = {}
    for idx in range(n):
        groups.setdefault(_find(idx), []).append(items_with_ids[idx])

    duplicate_clusters = [
        [
            {"id": x["id"], "title": x["title"], "org": x["org"], "url": x["url"], "deadline": x["deadline"], "brief_complete": x["brief_complete"]}
            for x in grp
        ]
        for grp in groups.values()
        if len(grp) > 1
    ]

    ambiguous_items = [
        {
            "id": x["id"], "title": x["title"], "org": x["org"], "url": x["url"],
            "deadline": x["deadline"], "location": x["location"],
            "ambiguity_reason": x["ambiguity_reason"], "eligibility_flags": x["eligibility_flags"],
        }
        for x in items_with_ids if x["needs_review"]
    ]

    direct_sorted = sorted(
        [x for x in items_with_ids if x["owner_fit_bucket"] == "direct"],
        key=lambda x: (-x["fit_score"], x["deadline"]),
    )
    top_candidates = [
        {
            "id": x["id"], "title": x["title"], "org": x["org"], "url": x["url"],
            "deadline": x["deadline"], "location": x["location"],
            "fit_score": x["fit_score"], "why_it_fits": x["why_it_fits"],
        }
        for x in direct_sorted[:25]
    ]

    out_obj = {
        "generated_at": now_cairo().isoformat(),
        "total_items": len(items_with_ids),
        "brief_coverage": brief_cov,
        "duplicate_clusters": duplicate_clusters,
        "ambiguous_items": ambiguous_items,
        "top_candidates": top_candidates,
    }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[OK] stage2-prep complete: {len(items_with_ids)} items | brief_coverage={brief_cov}% | "
        f"clusters={len(duplicate_clusters)} | ambiguous={len(ambiguous_items)} -> {out_path}"
    )
    return 0


def _infer_missing_workers(inputs: list[str]) -> set[str]:
    """Workers listed as active in the digest whose worker_<name>.json is absent from --input.

    Only infers when at least one input follows the worker_<name>.json convention and all such
    names are known active workers (otherwise returns empty to avoid false positives).
    """
    names: set[str] = set()
    for inp in inputs:
        m = re.fullmatch(r"worker_(.+)\.json", Path(inp).name)
        if m:
            names.add(m.group(1))
    if not names or not DIGEST_FILE.exists():
        return set()
    try:
        dig = json.loads(DIGEST_FILE.read_text(encoding="utf-8"))
        active = {str(w) for w in (dig.get("run_meta", {}).get("active_workers") or [])}
    except Exception:
        return set()
    if not active or not names <= active:
        return set()
    return active - names


def _load_verified_tracked_ids() -> set[str]:
    """Load IDs of tracked items already verified healthy (or backfill-deferred) by cmd_pre."""
    if not DIGEST_FILE.exists():
        return set()
    try:
        dig = json.loads(DIGEST_FILE.read_text(encoding="utf-8"))
        raw = dig.get("verified_tracked_ids") or dig.get("run_meta", {}).get("verified_tracked_ids") or []
        return {str(x) for x in raw if x}
    except Exception:
        return set()


def _metadata_richness_score(item: dict[str, Any]) -> tuple[int, int, int]:
    """Deterministic score ranking metadata completeness for canonical-URL duplicate merging."""
    brief_obj = item.get("brief") if isinstance(item.get("brief"), dict) else {}
    brief_filled = sum(1 for k in BRIEF_KEYS if str(brief_obj.get(k) or "").strip())
    flags_obj = item.get("eligibility_flags") if isinstance(item.get("eligibility_flags"), dict) else {}
    flags_filled = sum(1 for v in flags_obj.values() if v is not None)
    text_fields = sum(
        1
        for k in ("org", "benefits", "why_it_fits", "eligibility_notes", "team_requirement", "stage_requirement", "location")
        if str(item.get(k) or "").strip()
    )
    text_len = sum(
        len(str(item.get(k) or "").strip())
        for k in ("title", "benefits", "why_it_fits", "eligibility_notes")
    )
    primary_pts = (
        (10 if brief_filled >= 4 else brief_filled)
        + (5 if eligibility_flags_are_complete(flags_obj) else flags_filled)
        + text_fields
        + (2 if not item.get("needs_review") else 0)
    )
    return (primary_pts, brief_filled + flags_filled, text_len)


def _merge_duplicate_items(a: dict[str, Any], b: dict[str, Any], today: date) -> dict[str, Any]:
    """Merge two incoming items sharing a canonical URL, keeping earlier valid deadline and richer metadata."""
    primary, secondary = (a, b) if _metadata_richness_score(a) >= _metadata_richness_score(b) else (b, a)
    merged = dict(primary)

    dl_a = parse_iso_date(str(a.get("deadline") or ""))
    dl_b = parse_iso_date(str(b.get("deadline") or ""))
    valid_a = dl_a if (dl_a is not None and dl_a >= today) else None
    valid_b = dl_b if (dl_b is not None and dl_b >= today) else None
    if valid_a is not None and valid_b is not None:
        merged["deadline"] = min(valid_a, valid_b).isoformat()
    elif valid_a is not None:
        merged["deadline"] = valid_a.isoformat()
    elif valid_b is not None:
        merged["deadline"] = valid_b.isoformat()
    else:
        merged["deadline"] = str(primary.get("deadline") or secondary.get("deadline") or "rolling").strip() or "rolling"

    for k in (
        "title", "org", "location", "track", "track_fit",
        "eligibility_level", "eligibility_notes", "team_requirement",
        "stage_requirement", "benefits", "why_it_fits",
    ):
        if not str(merged.get(k) or "").strip() and str(secondary.get(k) or "").strip():
            merged[k] = secondary[k]

    merged_brief = normalize_brief(primary.get("brief"), fallback=secondary.get("brief"))
    if merged_brief:
        merged["brief"] = merged_brief

    sec_flags = secondary.get("eligibility_flags") if isinstance(secondary.get("eligibility_flags"), dict) else {}
    pri_flags = primary.get("eligibility_flags") if isinstance(primary.get("eligibility_flags"), dict) else {}
    if sec_flags or pri_flags:
        comb_flags = dict(sec_flags)
        for fk, fv in pri_flags.items():
            if fv is not None or fk not in comb_flags:
                comb_flags[fk] = fv
        merged["eligibility_flags"] = comb_flags

    srcs_p = list(primary.get("sources") or ([primary["source"]] if primary.get("source") else []))
    srcs_s = list(secondary.get("sources") or ([secondary["source"]] if secondary.get("source") else []))
    all_srcs = list(dict.fromkeys(str(s) for s in (srcs_p + srcs_s) if s))
    if all_srcs:
        merged["sources"] = all_srcs

    if merged.get("fit_score") is None and secondary.get("fit_score") is not None:
        merged["fit_score"] = secondary["fit_score"]
    if (
        merged.get("needs_review")
        and not secondary.get("needs_review")
        and brief_is_complete(merged.get("brief"))
        and eligibility_flags_are_complete(merged.get("eligibility_flags"))
    ):
        merged["needs_review"] = False

    t_p = str(primary.get("title") or "").strip()
    t_s = str(secondary.get("title") or "").strip()
    merged_titles = list(dict.fromkeys(
        str(x) for x in (list(primary.get("merged_duplicate_titles") or []) + list(secondary.get("merged_duplicate_titles") or [])) if x
    ))
    if t_s and t_s != t_p and t_s not in merged_titles:
        merged_titles.append(t_s)
    if merged_titles:
        merged["merged_duplicate_titles"] = merged_titles

    merged_urls = list(dict.fromkeys(
        str(x).rstrip("/").lower()
        for x in (
            list(primary.get("merged_duplicate_urls") or [])
            + list(secondary.get("merged_duplicate_urls") or [])
            + [primary.get("url") or "", secondary.get("url") or "", primary.get("canonical_url") or "", secondary.get("canonical_url") or ""]
        )
        if str(x).strip()
    ))
    if merged_urls:
        merged["merged_duplicate_urls"] = merged_urls

    return merged


def _title_similarity(title_a: str, title_b: str) -> float:
    """Blended token-Jaccard and SequenceMatcher similarity for near-duplicate detection."""
    a_clean = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u0600-\u06ff\s]+", " ", (title_a or "").lower())).strip()
    b_clean = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u0600-\u06ff\s]+", " ", (title_b or "").lower())).strip()
    if not a_clean or not b_clean:
        return 0.0
    if a_clean == b_clean:
        return 1.0
    jac = _jaccard_sim(a_clean, b_clean)
    seq = SequenceMatcher(None, a_clean, b_clean).ratio()
    return max(jac, 0.55 * jac + 0.45 * seq)


def _is_near_duplicate_opp(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Return True if two items share canonical URL or are near-duplicate events (title + org/host + date window)."""
    ca = canonicalize_url(str(a.get("url", "")))
    cb = canonicalize_url(str(b.get("url", "")))
    if ca and cb and ca == cb:
        return True

    raw_ta = str(a.get("title", ""))
    raw_tb = str(b.get("title", ""))
    sim = _title_similarity(raw_ta, raw_tb)
    base_a = _strip_title_parenthetical(raw_ta)
    base_b = _strip_title_parenthetical(raw_tb)
    sim_base = _title_similarity(base_a, base_b) if min(len(base_a), len(base_b)) >= 15 else 0.0

    org_a = _norm_org_key(a)
    org_b = _norm_org_key(b)
    shared_anchors = _org_anchor_tokens(a) & _org_anchor_tokens(b)
    same_org_or_host = bool(
        (org_a and org_b and (
            org_a == org_b
            or (len(org_a) >= 6 and len(org_b) >= 6 and (org_a in org_b or org_b in org_a))
        ))
        or len(shared_anchors) >= 2
    )
    mon_a = _deadline_month(a.get("deadline"))
    mon_b = _deadline_month(b.get("deadline"))
    same_window = bool(mon_a and mon_b and mon_a == mon_b)

    if sim >= 0.85 and (same_window or same_org_or_host):
        return True
    if sim >= 0.72 and same_org_or_host and same_window:
        return True
    if sim_base >= 0.90 and same_org_or_host and same_window:
        return True
    ta = re.sub(r"\s+", " ", raw_ta.strip().lower())
    tb = re.sub(r"\s+", " ", raw_tb.strip().lower())
    if same_org_or_host and same_window and min(len(ta), len(tb)) >= 20 and (ta in tb or tb in ta):
        return True
    return False


def _dedup_incoming_by_canonical_url(items: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Collapse exact-canonical-URL AND near-duplicate events (fuzzy title + date/organizer) deterministically."""
    deduped: list[dict[str, Any]] = []
    by_canon_idx: dict[str, int] = {}
    for item in items:
        canon = canonicalize_url(str(item.get("url", "")))
        idx = by_canon_idx.get(canon) if canon else None
        if idx is None:
            for existing_idx, existing_item in enumerate(deduped):
                if _is_near_duplicate_opp(existing_item, item):
                    idx = existing_idx
                    break
        if idx is None:
            idx = len(deduped)
            if canon:
                by_canon_idx[canon] = idx
            deduped.append(item)
        else:
            deduped[idx] = _merge_duplicate_items(deduped[idx], item, today)
            merged_canon = canonicalize_url(str(deduped[idx].get("url", "")))
            if merged_canon:
                by_canon_idx[merged_canon] = idx
    return deduped


def cmd_merge(args: argparse.Namespace) -> int:
    now = now_cairo()
    today = now.date()
    today_str = today.isoformat()
    profile = load_profile()

    # A merge over a subset of workers must never age/close items it did not look at.
    failed_workers: set[str] = {str(w) for w in (getattr(args, "failed_workers", None) or [])}
    inferred_missing = _infer_missing_workers(list(args.input)) - failed_workers
    if inferred_missing:
        print(
            f"[warn] Digest lists worker(s) with no input file: {sorted(inferred_missing)}; treating as partial run (keep-missing).",
            file=sys.stderr,
        )
    failed_workers |= inferred_missing
    keep_missing = bool(args.keep_missing) or bool(failed_workers)
    verified_tracked_ids = _load_verified_tracked_ids()

    store = _get_store()
    if store.backend_name == "pg":
        try:
            store.sync_from_json()
        except Exception as exc:
            print(f"[warn] sync_from_json skipped: {exc}", file=sys.stderr)

    incoming: list[dict[str, Any]] = []
    rejected_today: list[dict[str, Any]] = []
    near_miss_today: list[dict[str, Any]] = []
    top_picks: list[dict[str, Any]] = []
    sources_checked: list[str] = []
    editorial_notes: list[str] = []

    valid_files_read = 0
    for inp in args.input:
        if inp != "-" and not Path(inp).exists():
            print(f"[warn] Skipping missing input file: {inp}", file=sys.stderr)
            continue
        try:
            part = _read_merge_payload(inp)
            incoming.extend(part["opportunities"])
            rejected_today.extend(part["rejected_today"])
            near_miss_today.extend(part["near_miss_today"])
            top_picks.extend(part["top_picks"])
            sources_checked.extend(str(s) for s in part["sources_checked"] if s)
            if part.get("editorial_note"):
                editorial_notes.append(part["editorial_note"])
            valid_files_read += 1
        except Exception as exc:
            print(f"[warn] Failed parsing {inp}: {exc}", file=sys.stderr)

    if valid_files_read == 0:
        print("[error] No valid input JSON files could be loaded.", file=sys.stderr)
        return 1

    decisions: dict[str, Any] | None = None
    decisions_path = getattr(args, "decisions", "") or ""
    if decisions_path and Path(decisions_path).exists():
        try:
            dec_raw = json.loads(Path(decisions_path).read_text(encoding="utf-8"))
            if isinstance(dec_raw, dict):
                decisions = dec_raw
        except Exception as exc:
            print(f"[warn] Failed parsing stage2 decisions ({decisions_path}): {exc}; using deterministic fallback.", file=sys.stderr)

    if decisions is not None:
        drop_to_keep: dict[str, str] = {}
        for grp in decisions.get("merge_groups") or []:
            if not isinstance(grp, dict):
                continue
            kid = str(grp.get("keep_id") or "").strip()
            for did in (grp.get("drop_ids") or []):
                if did and kid and str(did) != kid:
                    drop_to_keep[str(did)] = kid

        adjudication_map: dict[str, dict[str, Any]] = {}
        for adj in decisions.get("adjudications") or []:
            if isinstance(adj, dict) and adj.get("id"):
                adjudication_map[str(adj["id"])] = adj

        if drop_to_keep or adjudication_map:
            kept_incoming: list[dict[str, Any]] = []
            by_oid_tmp: dict[str, dict[str, Any]] = {}
            dropped_sources: dict[str, list[str]] = {}
            for it in incoming:
                if not isinstance(it, dict):
                    continue
                oid = str(it.get("id") or make_opportunity_id(
                    url=str(it.get("url", "")),
                    org=str(it.get("org", "")),
                    title=str(it.get("title", "")),
                    deadline=str(it.get("deadline", "")).strip() or "rolling",
                ))
                if oid in drop_to_keep:
                    kid = drop_to_keep[oid]
                    srcs = list(it.get("sources") or ([it["source"]] if it.get("source") else []))
                    dropped_sources.setdefault(kid, []).extend(str(s) for s in srcs if s)
                    continue
                adj = adjudication_map.get(oid)
                if adj:
                    verdict = str(adj.get("verdict") or "keep").lower()
                    if verdict == "reject":
                        rejected_today.append({
                            "title": it.get("title", ""),
                            "org": it.get("org", ""),
                            "url": it.get("url", ""),
                            "reason": str(adj.get("reason") or "Stage 2 rejected"),
                            "recheck_after": "",
                        })
                        continue
                    if verdict == "keep":
                        it = {**it, "review_state": "approved"}
                    elif verdict == "needs_admin":
                        it = {**it, "review_state": "pending"}
                    if isinstance(adj.get("flags_fix"), dict) and adj["flags_fix"]:
                        merged_flags = dict(it.get("eligibility_flags") or {})
                        merged_flags.update(adj["flags_fix"])
                        it = {**it, "eligibility_flags": merged_flags}
                by_oid_tmp[oid] = it
                kept_incoming.append(it)
            for kid, extra_srcs in dropped_sources.items():
                if kid in by_oid_tmp:
                    cur_s = list(by_oid_tmp[kid].get("sources") or ([by_oid_tmp[kid]["source"]] if by_oid_tmp[kid].get("source") else []))
                    by_oid_tmp[kid]["sources"] = list(dict.fromkeys([str(s) for s in cur_s] + extra_srcs))
            incoming = kept_incoming

        if isinstance(decisions.get("top_picks"), list) and decisions["top_picks"]:
            top_picks = list(decisions["top_picks"])
        if str(decisions.get("editorial_note") or "").strip():
            editorial_notes = [str(decisions["editorial_note"]).strip()]

    # Deduplicate sources_checked preserving order
    sources_checked = list(dict.fromkeys(sources_checked))

    history = store.load_history()
    opps: dict[str, dict[str, Any]] = history.get("opportunities", {})

    title_index: dict[str, str] = {}
    canon_index: dict[str, str] = {}
    for oid, rec in opps.items():
        nt = re.sub(r"\s+", " ", str(rec.get("title", "")).strip().lower())
        if nt:
            title_index[nt] = oid
        rcanon = canonicalize_url(str(rec.get("url", "")))
        if rcanon:
            if rcanon not in canon_index or rec.get("status") == "open":
                canon_index[rcanon] = oid

    enriched_by_id: dict[str, dict[str, Any]] = {}
    seen_open_ids: set[str] = set()
    migrated_old_ids: list[str] = []
    skipped_expired = 0
    schema_warnings_cnt = 0

    filtered_incoming: list[dict[str, Any]] = []
    for item in incoming:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        title = str(item.get("title", "")).strip()
        deadline = str(item.get("deadline", "")).strip() or "rolling"
        if not title and not url:
            continue
        dl = parse_iso_date(deadline)
        if dl is not None and dl < today:
            skipped_expired += 1
            continue
        filtered_incoming.append(item)

    deduped_incoming = _dedup_incoming_by_canonical_url(filtered_incoming, today)

    for item in deduped_incoming:
        url = str(item.get("url", "")).strip()
        org = str(item.get("org", "")).strip()
        title = str(item.get("title", "")).strip()
        deadline = str(item.get("deadline", "")).strip() or "rolling"

        opp_id = make_opportunity_id(url=url, org=org, title=title, deadline=deadline)
        existing = opps.get(opp_id)
        migrated_from_id: str | None = None
        canon_url = canonicalize_url(url)

        if existing is None:
            legacy_id = _legacy_url_id(url)
            if legacy_id and legacy_id in opps:
                cand = opps[legacy_id]
                cand_title = re.sub(r"\s+", " ", str(cand.get("title", "")).strip().lower())
                in_title = re.sub(r"\s+", " ", title.lower())
                if not is_root_only_url(canon_url) or cand_title == in_title:
                    existing = cand
                    migrated_from_id = legacy_id
        if existing is None and canon_url and canon_url in canon_index:
            cand_id = canon_index[canon_url]
            cand = opps.get(cand_id)
            if cand is not None:
                if not is_root_only_url(canon_url) or (
                    _jaccard_sim(title, str(cand.get("title", ""))) >= 0.35
                    or (_norm_org_key(item) and _norm_org_key(item) == _norm_org_key(cand))
                ):
                    existing = cand
                    migrated_from_id = cand_id
        if existing is None and title:
            nt = re.sub(r"\s+", " ", title.lower())
            old_id = title_index.get(nt)
            if old_id and old_id in opps:
                existing = opps[old_id]
                migrated_from_id = old_id
        if existing is None and title:
            for cand_id, cand in opps.items():
                if cand.get("status") == "open" and _is_near_duplicate_opp(cand, item):
                    existing = cand
                    migrated_from_id = cand_id
                    break

        if existing is None:
            is_new = True
            first_seen = today_str
            deadline_changed = False
            prev_deadline = None
            user_status = "none"
            user_notes = ""
        else:
            was_rejected = existing.get("status") == "rejected"
            is_new = was_rejected or (existing.get("first_seen") == today_str)
            first_seen = today_str if was_rejected else existing.get("first_seen", today_str)
            prev_deadline = existing.get("deadline")
            deadline_changed = bool(
                prev_deadline and deadline and prev_deadline != deadline
                and parse_iso_date(prev_deadline) is not None
                and parse_iso_date(deadline) is not None
            )
            user_status = existing.get("user_status", "none")
            if user_status not in VALID_USER_STATUSES:
                user_status = "none"
            user_notes = str(existing.get("user_notes", "") or "")

        if user_status == "none" and item.get("user_status") in VALID_USER_STATUSES:
            user_status = item["user_status"]

        badges, days_left = compute_badges(is_new, deadline, today, deadline_changed=deadline_changed)
        calendar_url = build_calendar_url(item, deadline)
        fit_score = compute_fit_score(item, profile=profile)
        brief_obj = normalize_brief(item.get("brief"), fallback=existing.get("brief") if existing else None)
        raw_flags_in = item.get("eligibility_flags")
        if not (isinstance(raw_flags_in, dict) and raw_flags_in) and existing:
            raw_flags_in = existing.get("eligibility_flags")
        flags_obj = normalize_eligibility_flags(raw_flags_in, item)
        bucket, blocker_tag = personal_filter({"eligibility_flags": flags_obj, "fit_score": fit_score}, profile=profile)

        raw_review_state = str(item.get("review_state") or "").strip().lower()
        if raw_review_state in {"pending", "approved", "rejected"}:
            review_state = raw_review_state
        elif bool(item.get("needs_review", False)):
            review_state = "pending"
        else:
            review_state = "approved"

        link_chk = item.get("link_check") if isinstance(item.get("link_check"), dict) else {}
        is_blocked_403 = (
            str(item.get("evidence_status") or "").upper() == "UNVERIFIED_BLOCKED"
            or bool(link_chk.get("blocked"))
            or link_chk.get("http_status") in {401, 403, 429}
        )
        if is_blocked_403:
            if not str(item.get("deadline") or "").strip() or str(item.get("deadline")).lower() == "rolling":
                deadline = "unverified"
                days_left = None
                badges = ["⚠️ Unverified (Blocked)" if not is_new else "🔥 New · ⚠️ Blocked"]
            review_state = "pending"

        record = {
            **item,
            "id": opp_id,
            "deadline": deadline,
            "canonical_url": canonicalize_url(url),
            "first_seen": first_seen,
            "last_seen": today_str,
            "status": "open",
            "review_state": review_state,
            "missed_runs": 0,
            "days_left": days_left,
            "fit_score": fit_score,
            "badges": badges,
            "calendar_url": calendar_url,
            "is_new_today": is_new,
            "is_urgent_lt_7d": (days_left is not None and 0 <= days_left <= 7),
            "deadline_changed": deadline_changed,
            "user_status": user_status,
            "user_notes": user_notes,
            "eligibility_flags": flags_obj,
            "owner_fit_bucket": bucket,
            "owner_blocker_tag": blocker_tag,
            "evidence_status": "UNVERIFIED_BLOCKED" if is_blocked_403 else ("Conditional" if ("⚠️" in str(item.get("eligibility_level", "")) or bucket == "near_miss") else "Verified"),
            "block_reason": str(item.get("block_reason") or link_chk.get("block_reason") or ""),
        }
        if brief_obj:
            record["brief"] = brief_obj
        if deadline_changed:
            record["previous_deadline"] = prev_deadline

        if validate_opportunity_schema(record):
            schema_warnings_cnt += 1

        if migrated_from_id and migrated_from_id != opp_id:
            opps.pop(migrated_from_id, None)
            migrated_old_ids.append(migrated_from_id)

        opps[opp_id] = record
        enriched_by_id[opp_id] = record
        seen_open_ids.add(opp_id)

    # Persist rejected_today into history.json
    rejected_records: list[dict[str, Any]] = []
    seen_rej_ids: set[str] = set()
    for rej in rejected_today:
        if not isinstance(rej, dict):
            continue
        r_url = str(rej.get("url", "")).strip()
        r_org = str(rej.get("org", "")).strip()
        r_title = str(rej.get("title", "")).strip()
        r_reason = str(rej.get("reason", "")).strip() or "لم يستوفِ شروط الأهلية"
        r_recheck = str(rej.get("recheck_after", "")).strip()
        if not r_title and not r_url:
            continue
        rej_id = make_opportunity_id(url=r_url, org=r_org, title=r_title, deadline="")
        if rej_id in seen_open_ids or rej_id in seen_rej_ids:
            continue
        if rej_id not in opps:
            nt = re.sub(r"\s+", " ", r_title.lower())
            if nt and nt in title_index:
                rej_id = title_index[nt]
        seen_rej_ids.add(rej_id)
        prev = opps.get(rej_id, {})
        rej_rec = {
            **prev,
            "id": rej_id,
            "title": r_title or prev.get("title", ""),
            "org": r_org or prev.get("org", ""),
            "url": r_url or prev.get("url", ""),
            "canonical_url": canonicalize_url(r_url or prev.get("url", "")),
            "status": "rejected",
            "rejection_reason": r_reason,
            "rejected_on": today_str,
            "recheck_after": r_recheck,
            "first_seen": prev.get("first_seen", today_str),
            "last_seen": today_str,
        }
        opps[rej_id] = rej_rec
        rejected_records.append(rej_rec)

    # Expire past-deadline items & safely carry forward still-valid open items
    closed_early = 0
    carried_forward = 0
    all_expected_loaded = (valid_files_read == len(args.input))
    is_full_run = all_expected_loaded and len(enriched_by_id) >= 5

    for oid, rec in opps.items():
        if rec.get("status") != "open":
            continue
        dl = parse_iso_date(rec.get("deadline"))
        if dl is not None and dl < today:
            rec["status"] = "expired"
            continue
        if oid not in seen_open_ids:
            # Rolling items stay open unless explicitly rejected
            if dl is None:
                badges, days_left = compute_badges(False, rec.get("deadline"), today)
                c_flags = normalize_eligibility_flags(rec.get("eligibility_flags"), rec)
                c_fit = compute_fit_score(rec, profile=profile)
                c_bucket, c_blocker = personal_filter({"eligibility_flags": c_flags, "fit_score": c_fit}, profile=profile)
                carried = {
                    **rec,
                    "days_left": days_left,
                    "badges": badges,
                    "is_new_today": False,
                    "is_urgent_lt_7d": False,
                    "fit_score": c_fit,
                    "eligibility_flags": c_flags,
                    "owner_fit_bucket": c_bucket,
                    "owner_blocker_tag": c_blocker,
                }
                opps[oid] = carried
                enriched_by_id[oid] = carried
                carried_forward += 1
                continue

            if is_full_run and not keep_missing and oid not in verified_tracked_ids:
                rec["missed_runs"] = int(rec.get("missed_runs", 0)) + 1
                if rec["missed_runs"] >= 2:
                    rec["status"] = "closed"
                    rec["closed_on"] = today_str
                    closed_early += 1
                    continue

            # Still valid & not explicitly rejected (or missed < 2 runs): carry forward safely!
            badges, days_left = compute_badges(False, rec.get("deadline"), today)
            c_flags = normalize_eligibility_flags(rec.get("eligibility_flags"), rec)
            c_fit = compute_fit_score(rec, profile=profile)
            c_bucket, c_blocker = personal_filter({"eligibility_flags": c_flags, "fit_score": c_fit}, profile=profile)
            carried = {
                **rec,
                "days_left": days_left,
                "badges": badges,
                "is_new_today": False,
                "is_urgent_lt_7d": (days_left is not None and 0 <= days_left <= 7),
                "fit_score": c_fit,
                "eligibility_flags": c_flags,
                "owner_fit_bucket": c_bucket,
                "owner_blocker_tag": c_blocker,
            }
            opps[oid] = carried
            enriched_by_id[oid] = carried
            carried_forward += 1

    all_active = list(enriched_by_id.values())
    brief_cov = compute_brief_coverage(all_active)

    enriched = [r for r in all_active if r.get("owner_fit_bucket", "direct") == "direct"]
    enriched.sort(
        key=lambda r: (
            0 if r["days_left"] is not None else 1,
            r["days_left"] if r["days_left"] is not None else 9999,
            -r["fit_score"],
        )
    )

    new_count = sum(1 for r in enriched if r["is_new_today"])
    urgent_count = sum(1 for r in enriched if r["is_urgent_lt_7d"])
    applied_count = sum(1 for r in enriched if r.get("user_status") == "applied")
    saved_count = sum(1 for r in enriched if r.get("user_status") == "saved")
    avg_fit = round(sum(r["fit_score"] for r in enriched) / len(enriched)) if enriched else 0

    history["last_run"] = now.isoformat()
    history["opportunities"] = opps
    store.save_history(history)
    for old_id in dict.fromkeys(migrated_old_ids):
        if old_id not in opps:
            try:
                store.delete_opportunity(old_id)
            except Exception:
                pass

    if DIGEST_FILE.exists():
        try:
            dig = json.loads(DIGEST_FILE.read_text(encoding="utf-8"))
            sc_ids = dig.get("run_meta", {}).get("approved_scout_ids") or []
            sc_workers = dig.get("run_meta", {}).get("approved_scout_workers") or {}
            # A Scout submission whose worker failed was never processed: keep it 'approved'
            # so it is offered again next run instead of being silently marked merged.
            sc_ids = [x for x in sc_ids if sc_workers.get(str(x)) not in failed_workers]
            if sc_ids:
                store.mark_scout_merged([int(x) for x in sc_ids])
            sh_list = dig.get("run_meta", {}).get("source_health") or []
            store.record_run(
                started_at=now,
                finished_at=now_cairo(),
                stats={
                    "total_catalog_open": len(all_active),
                    "total_active_owner": len(enriched),
                    "brief_coverage": brief_cov,
                    "new_today": new_count,
                    "failed_workers": sorted(failed_workers),
                },
                source_health=sh_list,
            )
        except Exception:
            pass

    near_miss_clean: list[dict[str, Any]] = []
    seen_nm_ids: set[str] = set()
    for nm_opp in [r for r in all_active if r.get("owner_fit_bucket") == "near_miss"]:
        nid = nm_opp["id"]
        if nid in seen_nm_ids:
            continue
        seen_nm_ids.add(nid)
        near_miss_clean.append({
            "id": nid,
            "title": nm_opp.get("title", ""),
            "org": nm_opp.get("org", ""),
            "url": nm_opp.get("url", ""),
            "deadline": nm_opp.get("deadline", "rolling"),
            "days_left": nm_opp.get("days_left"),
            "location": str(nm_opp.get("location", "")).strip(),
            "blocker_tag": str(nm_opp.get("owner_blocker_tag") or "شروط إضافية"),
            "why_not_direct": str(nm_opp.get("eligibility_notes") or f"يُدرج في Near-Miss ({nm_opp.get('owner_blocker_tag')})"),
            "benefits": str(nm_opp.get("benefits", "")).strip(),
        })

    direct_ids = {r["id"] for r in enriched}
    for nm in near_miss_today:
        if not isinstance(nm, dict):
            continue
        nm_title = str(nm.get("title", "")).strip()
        nm_url = str(nm.get("url", "")).strip()
        nm_org = str(nm.get("org", "")).strip()
        nm_dl = str(nm.get("deadline", "")).strip() or "rolling"
        if not nm_title and not nm_url:
            continue
        dl_parsed = parse_iso_date(nm_dl)
        if dl_parsed is not None and dl_parsed < today:
            continue
        nm_id = make_opportunity_id(url=nm_url, org=nm_org, title=nm_title, deadline=nm_dl)
        if nm_id in direct_ids or nm_id in seen_nm_ids:
            continue
        seen_nm_ids.add(nm_id)
        days_left_nm = (dl_parsed - today).days if dl_parsed is not None else None
        near_miss_clean.append({
            "id": nm_id,
            "title": nm_title,
            "org": nm_org,
            "url": nm_url,
            "deadline": nm_dl,
            "days_left": days_left_nm,
            "location": str(nm.get("location", "")).strip(),
            "blocker_tag": str(nm.get("blocker_tag", "شروط إضافية")).strip(),
            "why_not_direct": str(nm.get("why_not_direct", nm.get("reason", ""))).strip(),
            "benefits": str(nm.get("benefits", "")).strip(),
        })
    near_miss_clean.sort(key=lambda x: (0 if x["days_left"] is not None else 1, x["days_left"] if x["days_left"] is not None else 9999))

    # Deduplicate & rank top_picks by matched opportunity fit_score (keeping best 3 unique picks)
    ranked_picks: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    seen_pick_ids: set[str] = set()
    for pk in top_picks:
        if not isinstance(pk, dict):
            continue
        needle = str(pk.get("url_or_title") or pk.get("url") or pk.get("title") or "").strip().lower()
        if not needle:
            continue
        matched_opp = None
        for o in enriched:
            if needle in str(o.get("url", "")).lower() or needle in str(o.get("title", "")).lower():
                matched_opp = o
                break
        if matched_opp is not None:
            mid = matched_opp["id"]
            if mid in seen_pick_ids or matched_opp.get("user_status") == "dismissed":
                continue
            seen_pick_ids.add(mid)
            sort_key = (
                -int(matched_opp.get("fit_score", 70)),
                0 if matched_opp.get("is_new_today") else 1,
                matched_opp.get("days_left") if matched_opp.get("days_left") is not None else 999,
            )
            ranked_picks.append((sort_key, pk))
        else:
            if needle in seen_pick_ids:
                continue
            seen_pick_ids.add(needle)
            ranked_picks.append(((-60, 1, 999), pk))
    ranked_picks.sort(key=lambda pair: pair[0])
    top_picks_clean = [pk for _, pk in ranked_picks[:5]]

    output_obj = {
        "radar_version": RADAR_VERSION,
        "today_cairo": today_str,
        "generated_at_cairo": now.strftime("%Y-%m-%d %H:%M"),
        "summary": {
            "total_active": len(enriched),
            "total_catalog_open": len(all_active),
            "brief_coverage": brief_cov,
            "schema_warnings": schema_warnings_cnt,
            "new_today": new_count,
            "urgent_lt_7d": urgent_count,
            "applied_count": applied_count,
            "saved_count": saved_count,
            "avg_fit_score": avg_fit,
            "skipped_expired": skipped_expired,
            "rejected_today_count": len(rejected_records),
            "near_miss_count": len(near_miss_clean),
            "closed_early_count": closed_early,
        },
        "top_picks": top_picks_clean,
        "near_miss": near_miss_clean,
        "rejected_today": [
            {
                "title": r.get("title", ""),
                "org": r.get("org", ""),
                "url": r.get("url", ""),
                "reason": r.get("rejection_reason", ""),
                "recheck_after": r.get("recheck_after", ""),
            }
            for r in rejected_records
        ],
        "sources_checked": sources_checked,
        "editorial_note": " | ".join(editorial_notes),
        "opportunities": enriched,
    }

    if args.output:
        Path(args.output).write_text(json.dumps(output_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[OK] Merged {len(enriched)} owner-fit ({len(all_active)} catalog open) opportunities from {valid_files_read} file(s) "
            f"[store={store.backend_name}, brief_coverage={brief_cov}%] "
            f"(new: {new_count}, urgent <7d: {urgent_count}, near_miss: {len(near_miss_clean)}, "
            f"rejected_today: {len(rejected_records)}, closed_early: {closed_early}, skipped_expired: {skipped_expired}"
            f"{', PARTIAL failed_workers=' + ','.join(sorted(failed_workers)) if failed_workers else ''}). "
            f"Enriched output saved to {args.output}"
        )
    else:
        print(json.dumps(output_obj, ensure_ascii=False, indent=2))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    import radar_render  # type: ignore

    enriched_path = Path(args.enriched)
    digest_path = Path(args.digest) if args.digest else DIGEST_FILE
    editorial_path = Path(args.editorial) if args.editorial else None

    enriched = json.loads(enriched_path.read_text(encoding="utf-8"))
    digest = json.loads(digest_path.read_text(encoding="utf-8")) if digest_path.exists() else {}
    editorial = (
        json.loads(editorial_path.read_text(encoding="utf-8"))
        if editorial_path and editorial_path.exists()
        else None
    )

    profile = load_profile()
    history = load_history()
    hist_opps = history.get("opportunities", {})
    for o in enriched.get("opportunities", []):
        oid = o.get("id")
        if oid and oid in hist_opps:
            o["user_status"] = hist_opps[oid].get("user_status", o.get("user_status", "none"))
            o["user_notes"] = hist_opps[oid].get("user_notes", o.get("user_notes", ""))
        if "fit_score" not in o or o["fit_score"] is None:
            o["fit_score"] = compute_fit_score(o, profile=profile)

    out_path = Path(args.output) if args.output else Path(
        digest.get("run_meta", {}).get(
            "suggested_report_path",
            str(DESKTOP_DIR / f"Egypt_Opportunity_Radar_{now_cairo().strftime('%Y-%m-%d_%H-%M')}.html"),
        )
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_text = radar_render.render_html_report(enriched=enriched, digest=digest, editorial=editorial)
    out_path.write_text(html_text, encoding="utf-8")
    print(f"[OK] Rendered HTML report v{RADAR_VERSION}: {out_path} ({len(html_text):,} bytes)")
    return 0


def _load_notify_env() -> dict[str, str]:
    vals: dict[str, str] = {}
    if NOTIFY_ENV_FILE.exists():
        for line in NOTIFY_ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    for key in (
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "RADAR_TELEGRAM_BOT_TOKEN",
        "RADAR_TELEGRAM_CHAT_ID",
    ):
        if os.environ.get(key):
            vals[key] = os.environ[key].strip()
    return vals


def _redact_alert_text(text: str, extra_secrets: list[str] | None = None) -> str:
    try:
        from tools import failure_alert as _fa  # type: ignore

        known = list(_fa.collect_known_secrets(STATE_DIR))
        if extra_secrets:
            known.extend(extra_secrets)
        return _fa.redact_secrets(text, known)
    except Exception:
        out = str(text)
        for sec in extra_secrets or ():
            if sec and len(sec) >= 4:
                out = out.replace(sec, "[REDACTED]")
        out = re.sub(r"\bbot\d{6,}:[A-Za-z0-9_-]{20,}", "bot[REDACTED]", out)
        out = re.sub(r"(\b(?:postgres(?:ql)?|https?|redis|mysql)://[^:\s/@]+):([^@\s/]+)@", r"\1:[REDACTED]@", out)
        return out


def _send_telegram_html(text_html: str) -> str:
    env_vals = _load_notify_env()
    bot_token = env_vals.get("TELEGRAM_BOT_TOKEN") or env_vals.get("RADAR_TELEGRAM_BOT_TOKEN", "")
    chat_id = env_vals.get("TELEGRAM_CHAT_ID") or env_vals.get("RADAR_TELEGRAM_CHAT_ID", "")
    if not (bot_token and chat_id):
        return "skipped (not configured)"

    if len(text_html) > 3950:
        text_html = text_html[:3900] + "\n…"

    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text_html,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{bot_token}/sendMessage",
            data=payload,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            return f"sent (HTTP {resp.status})"
    except Exception as exc:
        safe_exc = _redact_alert_text(str(exc), [bot_token])
        return f"failed ({safe_exc})"


def _send_desktop_notification(title: str, body: str, urgency: str = "normal") -> bool:
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return False
    try:
        res = subprocess.run(
            [notify_bin, "-u", urgency, "-a", "Egypt Opportunity Radar", title, body],
            check=False,
            timeout=5,
            capture_output=True,
            text=True,
        )
        return res.returncode == 0
    except Exception:
        return False


def cmd_notify(args: argparse.Namespace) -> int:
    if args.failure:
        reason = _redact_alert_text(args.error or "توقف تشغيل الرادار بشكل غير متوقع")
        log_tail = ""
        if args.log and Path(args.log).exists():
            lines = Path(args.log).read_text(encoding="utf-8", errors="ignore").splitlines()
            log_tail = _redact_alert_text("\n".join(lines[-8:]))[:700]

        title = "⚠️ فشل تشغيل رادار الفرص"
        body = f"{reason}\nراجع السجل: {Path(args.log).name if args.log else 'logs/'}"
        desktop_ok = False if args.no_desktop else _send_desktop_notification(title, body, urgency="critical")

        tg_parts = [
            f"⚠️ <b>{html.escape(title)}</b>",
            f"• السبب: {html.escape(reason)}",
        ]
        if args.log:
            tg_parts.append(f"• السجل: <code>{html.escape(Path(args.log).name)}</code>")
        if log_tail:
            tg_parts.append(f"<pre>{html.escape(log_tail)}</pre>")
        tg_status = "skipped (--no-telegram)" if args.no_telegram else _send_telegram_html("\n".join(tg_parts))

        print(
            f"[OK] Failure alert finished — desktop: {'sent' if desktop_ok else 'skipped/unavailable'} | "
            f"telegram: {tg_status}"
        )
        return 0

    if not args.enriched:
        print("[error] --enriched is required unless --failure is set.", file=sys.stderr)
        return 1

    data = json.loads(Path(args.enriched).read_text(encoding="utf-8"))
    summary = data.get("summary", {})
    opps = data.get("opportunities", [])
    total = int(summary.get("total_active", len(opps)))
    new_today = int(summary.get("new_today", 0))
    urgent_cnt = int(summary.get("urgent_lt_7d", 0))
    report_path = args.report or ""
    report_name = Path(report_path).name if report_path else "Egypt_Opportunity_Radar.html"

    hist_opps = load_history().get("opportunities", {})
    active_opps = []
    for o in opps:
        ust = hist_opps.get(o.get("id", ""), {}).get("user_status", o.get("user_status", "none"))
        active_opps.append({**o, "user_status": ust})

    new_items = [o for o in active_opps if o.get("is_new_today") and o.get("user_status") != "dismissed"]
    new_items.sort(key=lambda x: (-x.get("fit_score", 0), x.get("days_left") if x.get("days_left") is not None else 999))

    urgent_items = [
        o for o in active_opps
        if o.get("is_urgent_lt_7d") and o.get("user_status") not in {"applied", "dismissed"}
    ]
    urgent_items.sort(key=lambda x: x.get("days_left") if x.get("days_left") is not None else 999)

    title = f"رادار الفرص v{RADAR_VERSION} جاهز 🎯"
    lines = [
        f"مفتوح: {total} | جديد اليوم 🔥: {new_today} | عاجل ≤7 أيام ⏰: {urgent_cnt}",
    ]
    if new_items:
        lines.append(f"أبرز جديد: {new_items[0].get('title', '')}")
    if urgent_items:
        top_u = urgent_items[0]
        lines.append(f"أقرب موعد: {top_u.get('title', '')} ({top_u.get('deadline', '')})")
    lines.append(f"الملف على الديسكتوب: {report_name}")
    body = "\n".join(lines)

    desktop_ok = False
    if not args.no_desktop:
        desktop_ok = _send_desktop_notification(
            title, body, urgency="critical" if urgent_cnt > 0 else "normal"
        )

    tg_status = "skipped (--no-telegram)"
    if not args.no_telegram:
        tg_lines = [
            f"🎯 <b>{html.escape(title)}</b> ({html.escape(str(data.get('today_cairo', '')))})",
            f"📊 مفتوح: <b>{total}</b> | جديد اليوم 🔥: <b>{new_today}</b> | عاجل ≤7 أيام ⏰: <b>{urgent_cnt}</b>",
        ]

        if new_items:
            tg_lines.append("\n🔥 <b>جديد اليوم:</b>")
            for n in new_items[:6]:
                ntitle = html.escape(str(n.get("title", "")))
                nurl = html.escape(str(n.get("url", "")), quote=True)
                ndl = html.escape(str(n.get("deadline", "rolling")))
                nfit = n.get("fit_score", "")
                fit_str = f" · 🎯 {nfit}%" if nfit else ""
                tg_lines.append(f'• <a href="{nurl}">{ntitle}</a> — {ndl}{fit_str}')

        if urgent_items:
            tg_lines.append("\n⏰ <b>عاجل (≤ 7 أيام):</b>")
            for u in urgent_items[:5]:
                utitle = html.escape(str(u.get("title", "")))
                uurl = html.escape(str(u.get("url", "")), quote=True)
                udl = html.escape(str(u.get("deadline", "")))
                dl_left = u.get("days_left")
                left_str = f" (متبقي {dl_left} يوم)" if dl_left is not None else ""
                tg_lines.append(f'• <a href="{uurl}">{utitle}</a> — {udl}{left_str}')

        tg_lines.append(f"\n📄 <code>{html.escape(report_name)}</code>")
        tg_status = _send_telegram_html("\n".join(tg_lines))

    print(
        f"[OK] Notify finished — desktop (notify-send): {'sent' if desktop_ok else 'skipped/unavailable'} | "
        f"telegram: {tg_status}"
    )
    return 0


def cmd_remind(args: argparse.Namespace) -> int:
    """Send smart deadline reminders (3d / 1d / 0d) ONLY for ⭐ saved opportunities."""
    today = now_cairo().date()
    profile = load_profile()
    remind_days = set(int(x) for x in profile.get("saved_reminder_days", [3, 1, 0]))

    store = _get_store()
    history = store.load_history()

    due: list[tuple[str, dict[str, Any], int, str]] = []
    for oid, rec in history.get("opportunities", {}).items():
        if rec.get("status") != "open":
            continue
        if rec.get("user_status") != "saved":
            continue
        dl = parse_iso_date(rec.get("deadline"))
        if dl is None:
            continue
        days_left = (dl - today).days
        if days_left not in remind_days:
            continue
        dl_iso = dl.isoformat()
        if not args.force and store.reminder_sent(oid, dl_iso, days_left):
            continue
        due.append((oid, rec, days_left, dl_iso))

    due.sort(key=lambda x: x[2])
    if not due:
        print(f"[OK] No due ⭐ saved reminders today ({today.isoformat()}).")
        return 0

    title = f"⭐ تذكير بمواعيد فرصك المحفوظة ({len(due)})"
    body_lines = []
    tg_lines = [f"⭐ <b>{html.escape(title)}</b>"]

    for _, rec, dleft, _ in due:
        when = "تقفل اليوم! 🚨" if dleft == 0 else ("غداً! ⏰" if dleft == 1 else f"خلال {dleft} أيام ⏳")
        rtitle = str(rec.get("title", ""))
        rurl = str(rec.get("url", ""))
        rdl = str(rec.get("deadline", ""))
        body_lines.append(f"• {rtitle} — {when} ({rdl})")
        tg_lines.append(f'• <a href="{html.escape(rurl, quote=True)}">{html.escape(rtitle)}</a> — <b>{when}</b> ({html.escape(rdl)})')

    if args.dry_run:
        print("[DRY-RUN] Would remind:\n" + "\n".join(body_lines))
        return 0

    desktop_ok = False if args.no_desktop else _send_desktop_notification(title, "\n".join(body_lines), urgency="critical")
    tg_status = "skipped (--no-telegram)" if args.no_telegram else _send_telegram_html("\n".join(tg_lines))

    for oid, _, dleft, dl_iso in due:
        store.mark_reminder(oid, dl_iso, dleft)

    print(
        f"[OK] Sent {len(due)} saved reminder(s) [store={store.backend_name}] — desktop: {'sent' if desktop_ok else 'skipped'} | telegram: {tg_status}"
    )
    return 0


def cmd_mark(args: argparse.Namespace) -> int:
    if args.status not in VALID_USER_STATUSES:
        print(f"[error] Invalid status '{args.status}'. Choose from: {sorted(VALID_USER_STATUSES)}", file=sys.stderr)
        return 1
    store = _get_store()
    res = store.set_user_state(args.id, status=args.status, note=args.note)
    if res is None:
        print(f"[error] Opportunity ID '{args.id}' not found.", file=sys.stderr)
        return 1
    print(f"[OK] Marked '{args.id}' as {res['status']} [store={store.backend_name}]")
    return 0


def cmd_unreject(args: argparse.Namespace) -> int:
    store = _get_store()
    if not store.delete_opportunity(args.id):
        print(f"[error] Opportunity ID '{args.id}' not found.", file=sys.stderr)
        return 1
    print(f"[OK] Removed '{args.id}' from rejection memory [store={store.backend_name}]")
    return 0


def cmd_sync_state(args: argparse.Namespace) -> int:
    src = Path(args.file)
    if not src.exists():
        print(f"[error] State file not found: {src}", file=sys.stderr)
        return 1
    payload = json.loads(src.read_text(encoding="utf-8"))
    states = payload.get("statuses", payload) if isinstance(payload, dict) else {}
    notes = payload.get("notes", {}) if isinstance(payload, dict) else {}
    if not isinstance(states, dict):
        print("[error] Invalid state JSON structure.", file=sys.stderr)
        return 1

    store = _get_store()
    updated = store.bulk_sync_user_state(states, notes if isinstance(notes, dict) else {})
    print(f"[OK] Synced {updated} opportunity status(es) [store={store.backend_name}]")

    if args.rerender and ENRICHED_FILE.exists():
        latest_reports = sorted(
            DESKTOP_DIR.glob("Egypt_Opportunity_Radar_*.html"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        out = str(latest_reports[0]) if latest_reports else ""
        render_ns = argparse.Namespace(
            enriched=str(ENRICHED_FILE),
            digest=str(DIGEST_FILE),
            editorial=None,
            output=out,
        )
        return cmd_render(render_ns)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    store = _get_store()
    if store.backend_name == "pg":
        try:
            store.sync_from_json()
        except Exception:
            pass
    import radar_sync_server  # type: ignore

    return radar_sync_server.run_server(host=args.host, port=args.port, verbose=args.verbose)


def cmd_publish(args: argparse.Namespace) -> int:
    rstore.load_env_files()
    channel_id = os.environ.get("RADAR_PUBLIC_CHANNEL_ID", "").strip()
    if not channel_id:
        print("[OK] RADAR_PUBLIC_CHANNEL_ID not set; publish skipped.")
        return 0
    store = _get_store()
    if store.backend_name != "pg":
        print("[warn] Postgres store required for idempotent public channel publishing; skipped.", file=sys.stderr)
        return 0
    env_vals = _load_notify_env()
    bot_token = env_vals.get("TELEGRAM_BOT_TOKEN") or env_vals.get("RADAR_TELEGRAM_BOT_TOKEN", "")
    if not bot_token:
        print("[warn] TELEGRAM_BOT_TOKEN missing; publish skipped.", file=sys.stderr)
        return 0

    with store._connect() as conn:  # type: ignore[attr-defined]
        rows = conn.execute(
            """
            SELECT id, title, org, url, deadline_raw, location, benefits, attribution
            FROM opportunities
            WHERE status = 'open' AND review_state = 'approved' AND published_at IS NULL
            ORDER BY fit_score_owner DESC NULLS LAST, created_at ASC
            LIMIT %s
            """,
            (int(args.limit),),
        ).fetchall()
        if not rows:
            print("[OK] No new approved unpublished opportunities.")
            return 0
        published_ids: list[str] = []
        for r in rows:
            lines = [f"🎯 <b>{html.escape(r['title'])}</b>"]
            if r.get("org"):
                lines.append(f"🏛️ {html.escape(r['org'])}")
            if r.get("location"):
                lines.append(f"📍 {html.escape(r['location'])}")
            if r.get("deadline_raw"):
                lines.append(f"📅 الموعد النهائي: {html.escape(r['deadline_raw'])}")
            if r.get("benefits"):
                lines.append(f"🎁 {html.escape(str(r['benefits'])[:220])}")
            attr = r.get("attribution")
            if isinstance(attr, dict) and attr.get("label"):
                lines.append(f"📡 المصدر: {html.escape(str(attr['label']))}")
            if r.get("url"):
                lines.append(f"\n🔗 {html.escape(r['url'])}")
            msg_html = "\n".join(lines)
            if args.dry_run:
                print(f"[DRY-RUN] Would publish {r['id']}: {r['title']}")
                continue
            payload = urllib.parse.urlencode({
                "chat_id": channel_id,
                "text": msg_html,
                "parse_mode": "HTML",
                "disable_web_page_preview": "true",
            }).encode("utf-8")
            req = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/sendMessage", data=payload, method="POST")
            with urllib.request.urlopen(req, timeout=12) as resp:
                if 200 <= resp.status < 300:
                    published_ids.append(r["id"])
        if published_ids and not args.dry_run:
            conn.execute("UPDATE opportunities SET published_at = now() WHERE id = ANY(%s)", (published_ids,))
            conn.commit()
    print(f"[OK] Published {len(published_ids)} opportunity(ies) to {channel_id}.")
    return 0


def _get_bot_username(bot_token: str) -> str:
    if not bot_token:
        return "<bot>"
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{bot_token}/getMe", timeout=6) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            return str(d.get("result", {}).get("username") or "<bot>")
    except Exception:
        return "<bot>"


def cmd_user(args: argparse.Namespace) -> int:
    import secrets
    store = _get_store()
    if store.backend_name != "pg":
        print("[error] `user` commands require Postgres store.", file=sys.stderr)
        return 1
    env_vals = _load_notify_env()
    bot_token = env_vals.get("TELEGRAM_BOT_TOKEN") or env_vals.get("RADAR_TELEGRAM_BOT_TOKEN", "")
    bot_uname = _get_bot_username(bot_token)
    token = secrets.token_urlsafe(12)

    with store._connect() as conn:  # type: ignore[attr-defined]
        if args.user_cmd == "create":
            govs = [g.strip().lower() for g in (args.gov or "").split(",") if g.strip()]
            acad = "fresh_grad" if getattr(args, "fresh_grad", False) else "undergrad"
            row = conn.execute(
                """
                INSERT INTO users (display_name, is_admin, academic_status, governorates, link_token)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, link_token
                """,
                (args.name, bool(args.admin), acad, govs, token),
            ).fetchone()
            conn.commit()
            print(f"[OK] Created user {row['id']} ({args.name})\n  Deep link: https://t.me/{bot_uname}?start={row['link_token']}")
            return 0
        if args.user_cmd == "token":
            row = conn.execute(
                "UPDATE users SET link_token = %s WHERE id = %s RETURNING id, link_token",
                (token, args.id),
            ).fetchone()
            if not row:
                print(f"[error] User ID '{args.id}' not found.", file=sys.stderr)
                return 1
            conn.commit()
            print(f"[OK] Rotated token for {row['id']}\n  Deep link: https://t.me/{bot_uname}?start={row['link_token']}")
            return 0
    return 1


def cmd_store(args: argparse.Namespace) -> int:
    store = _get_store()
    if args.store_cmd == "status":
        hist = store.load_history()
        opps = hist.get("opportunities", {})
        open_cnt = sum(1 for o in opps.values() if o.get("status") == "open")
        print(f"[OK] Store backend={store.backend_name} | total={len(opps)} | open={open_cnt} | history={HISTORY_FILE}")
        return 0
    if args.store_cmd == "export":
        hist = store.export_history_json(Path(args.output) if args.output else None)
        print(f"[OK] Exported {len(hist.get('opportunities', {}))} opportunities from {store.backend_name}.")
        return 0
    if args.store_cmd == "sync-from-json":
        cnt = store.sync_from_json()
        print(f"[OK] Reconciled {cnt} user state update(s) from history.json into {store.backend_name}.")
        return 0
    return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=f"Egypt Opportunity Radar Helper v{RADAR_VERSION}")
    sub = p.add_subparsers(dest="command", required=True)

    p_pre = sub.add_parser("pre", help="Clean history + health checks + RSS/APIs/Portals/Telegram -> prestep_digest.json")
    p_pre.add_argument("--days", type=int, default=LOOKBACK_DAYS, help="Lookback window in days (default: 14)")
    p_pre.add_argument("--no-rss", action="store_true", help="Skip all external collectors")
    p_pre.add_argument("--no-portals", action="store_true", help="Skip Egyptian portal HTML crawlers")
    p_pre.add_argument("--no-health-check", action="store_true", help="Skip HTTP link health checks")
    p_pre.add_argument("--no-prefetch", action="store_true", help="Skip deterministic detail-page pre-fetching")
    p_pre.set_defaults(func=cmd_pre)

    p_s2 = sub.add_parser("stage2-prep", help="Compute embeddings/clusters/ambiguous items for Stage 2 synthesizer")
    p_s2.add_argument("--input", nargs="+", required=True, help="Worker JSON files")
    p_s2.add_argument("--output", default=str(STATE_DIR / "work" / "stage2_input.json"))
    p_s2.set_defaults(func=cmd_stage2_prep)

    p_merge = sub.add_parser("merge", help="Merge one or more verified worker JSON files into store")
    p_merge.add_argument("--input", nargs="+", required=True, help="One or more verified JSON files (or '-')")
    p_merge.add_argument("--output", help="Optional path to write enriched JSON output")
    p_merge.add_argument("--decisions", default="", help="Optional Stage 2 synthesizer decisions JSON")
    p_merge.add_argument("--keep-missing", action="store_true", help="Do not mark omitted open items as closed")
    p_merge.add_argument("--failed-workers", nargs="*", default=[], help="Workers that failed this run (implies --keep-missing; their Scout submissions stay approved)")
    p_merge.set_defaults(func=cmd_merge)

    p_render = sub.add_parser("render", help="Deterministically render the RTL HTML report from enriched JSON")
    p_render.add_argument("--enriched", default=str(ENRICHED_FILE), help="Path to enriched_today.json")
    p_render.add_argument("--digest", default=str(DIGEST_FILE), help="Path to prestep_digest.json")
    p_render.add_argument("--editorial", default="", help="Optional path to editorial JSON")
    p_render.add_argument("--output", default="", help="Output HTML file path")
    p_render.set_defaults(func=cmd_render)

    p_notify = sub.add_parser("notify", help="Send desktop notification and HTML Telegram digest (or failure alert)")
    p_notify.add_argument("--enriched", default="", help="Path to enriched JSON produced by merge")
    p_notify.add_argument("--report", default="", help="Path to generated HTML report")
    p_notify.add_argument("--failure", action="store_true", help="Send failure alert instead of normal digest")
    p_notify.add_argument("--error", default="", help="Failure summary message (with --failure)")
    p_notify.add_argument("--log", default="", help="Log file path to attach tail snippet (with --failure)")
    p_notify.add_argument("--no-desktop", action="store_true", help="Skip Linux notify-send notification")
    p_notify.add_argument("--no-telegram", action="store_true", help="Skip Telegram notification")
    p_notify.set_defaults(func=cmd_notify)

    p_rem = sub.add_parser("remind", help="Send 3d/1d/0d reminders for ⭐ saved opportunities")
    p_rem.add_argument("--dry-run", action="store_true", help="Print due reminders without sending or logging")
    p_rem.add_argument("--force", action="store_true", help="Ignore reminder_log.json deduplication")
    p_rem.add_argument("--no-desktop", action="store_true", help="Skip Linux notify-send notification")
    p_rem.add_argument("--no-telegram", action="store_true", help="Skip Telegram notification")
    p_rem.set_defaults(func=cmd_remind)

    p_mark = sub.add_parser("mark", help="Mark personal tracking status (saved/applied/dismissed/none)")
    p_mark.add_argument("--id", required=True, help="Opportunity ID")
    p_mark.add_argument("--status", required=True, choices=sorted(VALID_USER_STATUSES))
    p_mark.add_argument("--note", default=None, help="Optional personal note")
    p_mark.set_defaults(func=cmd_mark)

    p_unrej = sub.add_parser("unreject", help="Remove a rejected opportunity from the store (Postgres-first)")
    p_unrej.add_argument("--id", required=True, help="Opportunity ID")
    p_unrej.set_defaults(func=cmd_unreject)

    p_sync = sub.add_parser("sync-state", help="Import exported HTML user state JSON into history.json")
    p_sync.add_argument("--file", required=True, help="Path to exported radar_user_state.json")
    p_sync.add_argument("--rerender", action="store_true", help="Re-render latest Desktop HTML report after sync")
    p_sync.set_defaults(func=cmd_sync_state)

    p_srv = sub.add_parser("serve", help="Run the Sync & API Server on 127.0.0.1:8765")
    p_srv.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_srv.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_srv.add_argument("--verbose", action="store_true", help="Log HTTP requests")
    p_srv.set_defaults(func=cmd_serve)

    p_pub = sub.add_parser("publish", help="Publish newly approved opportunities to RADAR_PUBLIC_CHANNEL_ID")
    p_pub.add_argument("--limit", type=int, default=10)
    p_pub.add_argument("--dry-run", action="store_true")
    p_pub.set_defaults(func=cmd_publish)

    p_usr = sub.add_parser("user", help="Manage Telegram / API users")
    u_sub = p_usr.add_subparsers(dest="user_cmd", required=True)
    u_create = u_sub.add_parser("create", help="Create user and generate Telegram deep link")
    u_create.add_argument("--name", required=True)
    u_create.add_argument("--admin", action="store_true")
    u_create.add_argument("--fresh-grad", action="store_true")
    u_create.add_argument("--gov", default="cairo,giza")
    u_create.set_defaults(func=cmd_user)
    u_tok = u_sub.add_parser("token", help="Rotate link token for a user UUID")
    u_tok.add_argument("--id", required=True)
    u_tok.set_defaults(func=cmd_user)

    p_st = sub.add_parser("store", help="Inspect, export, or sync unified store")
    s_sub = p_st.add_subparsers(dest="store_cmd", required=True)
    s_stat = s_sub.add_parser("status", help="Show active store backend & counts")
    s_stat.set_defaults(func=cmd_store)
    s_exp = s_sub.add_parser("export", help="Export DB state to history.json")
    s_exp.add_argument("--output", default="")
    s_exp.set_defaults(func=cmd_store)
    s_sync = s_sub.add_parser("sync-from-json", help="Reconcile offline history.json edits into Postgres")
    s_sync.set_defaults(func=cmd_store)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
