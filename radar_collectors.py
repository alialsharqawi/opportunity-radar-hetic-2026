#!/usr/bin/env python3
"""
Egypt Opportunity Radar v6.0 — Multi-Source Deterministic Collectors
Zero external dependencies for HTTP collectors (Python 3.10+ stdlib; optional Playwright via .venv).

Collectors:
  1. Devpost Expanded Online Open Hackathons API (all relevant tech themes)
  2. GDG Community Live API (filtered strictly to Egypt chapters & Africa/Cairo)
  3. MLH Official Season Markdown Schedule (https://www.mlh.com/seasons/<year>/events.md)
  4. Egyptian & Global Portals Watcher (sources_egypt.json) with JSON-LD (date & spam filtered),
     clean Anchor extraction (ignoring SVG/style/script), university nav-noise suppression,
     Content-Hash Diffing, and optional Playwright headless rendering
  5. Public Telegram Channels Reader (telegram_channels.txt via https://t.me/s/<channel>)
     with per-channel worker routing and clean HTML parsing
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import html
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import radar_rules as rr

CAIRO_TZ = ZoneInfo("Africa/Cairo")
STATE_DIR = Path(__file__).resolve().parent
SOURCES_EGYPT_FILE = STATE_DIR / "sources_egypt.json"
TELEGRAM_CHANNELS_FILE = STATE_DIR / "telegram_channels.txt"
PORTAL_HASHES_FILE = STATE_DIR / "portal_hashes.json"

LEGACY_WORKER_MAP: dict[str, str] = {
    "egypt": "egypt_events",
    "hackathons": "hackathons",
    "founders": "incubators",
}

SIX_TO_LEGACY_WORKER_MAP: dict[str, str] = {
    "egypt_events": "egypt",
    "egypt_institutions": "egypt",
    "internships": "egypt",
    "hackathons": "hackathons",
    "incubators": "founders",
    "grants": "founders",
}

DEFAULT_VERTICAL_BY_WORKER: dict[str, str] = {
    "egypt_events": "tech",
    "egypt_institutions": "tech",
    "internships": "internships",
    "hackathons": "tech",
    "incubators": "business",
    "grants": "grants",
    "egypt": "tech",
    "founders": "business",
}


def resolve_worker(raw_worker: str | None, legacy3: bool = False) -> str:
    w = (raw_worker or "egypt_events").strip().lower()
    if legacy3:
        return SIX_TO_LEGACY_WORKER_MAP.get(w, w if w in {"egypt", "hackathons", "founders"} else "founders")
    return LEGACY_WORKER_MAP.get(w, w)


def resolve_vertical(portal_or_feed: dict[str, Any]) -> str:
    v = str(portal_or_feed.get("vertical") or "").strip().lower()
    if v in {"tech", "business", "grants", "internships"}:
        return v
    hint = str(portal_or_feed.get("track_hint") or "").strip().lower()
    if "grant" in hint or "fellowship" in hint:
        return "grants"
    if "internship" in hint:
        return "internships"
    if "incubator" in hint or "startup" in hint:
        return "business"
    w = str(portal_or_feed.get("worker") or "").strip().lower()
    return DEFAULT_VERTICAL_BY_WORKER.get(w, "tech")

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

EGYPT_CHAPTER_RE = re.compile(
    r"\b("
    r"egypt|cairo|alexandria|giza|hurghada|mansoura|assiut|benha|banha|tanta|aswan|"
    r"beni[\s-]?suef|delta|ain\s+shams|helwan|zewail|nile\s+university|al[\s-]?azhar|"
    r"zagazig|sharqia|sharkia|menoufia|menofia|shibin|shebin|qalyubia|qaliubiya|"
    r"sadat\s+city|10th\s+of\s+ramadan|tenth\s+of\s+ramadan|"
    r"minia|sohag|fayoum|ismailia|port\s+said|damietta|damanhour|suez|"
    r"new\s+cairo|maadi|october\s+university|6th\s+of\s+october|shorouk|luxor|qena"
    r")\b",
    re.IGNORECASE,
)

EGYPT_POST_RE = re.compile(
    r"(\begypt\b|\bcairo\b|\balexandria\b|\bgiza\b|\bmenoufia\b|\bsharqia\b|\bqalyubia\b|"
    r"\bbenha\b|\bzagazig\b|\bitida\b|\btiec\b|\bcreativa\b|\biti\b|\bnti\b|"
    r"مصر|القاهرة|الجيزة|الإسكندرية|المنوفية|الشرقية|القليوبية|بنها|الزقازيق|إيتيدا|كريتيفا)",
    re.IGNORECASE,
)

HACKATHON_POST_RE = re.compile(
    r"(\bhackathon\b|\bdevpost\b|\bmlh\b|\bdorahacks\b|\blablab\b|\bdevfolio\b|\bunstop\b|هاكاثون|مسابقة\s+برمج)",
    re.IGNORECASE,
)


def _strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = re.sub(r"<(script|style|svg|noscript)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_VALID_HOSTNAME_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
_FINTECH_EGYPT_NOISE_PATH_RE = re.compile(r"/(?:webinar|get-inspired|[^/]*podcast)(?:/|$)", re.IGNORECASE)
_BSU_NOISE_TEXT_RE = re.compile(
    r"(?:المكتبة\s*الرقمية|فندق\s*المؤتمرات|conference\s+hotel|digital\s+library)",
    re.IGNORECASE,
)


def is_portal_noise_url(raw_url: str, text: str = "") -> bool:
    """Return True for obvious non-opportunity scraper noise URLs (surgical pre-filter before slicing)."""
    u = str(raw_url or "").strip()
    if not u:
        return True
    try:
        parsed = urllib.parse.urlsplit(u)
    except Exception:
        return True
    if parsed.scheme.lower() not in {"http", "https"}:
        return True

    raw_host = (parsed.hostname or "").strip().lower()
    if not raw_host or any(ch in raw_host for ch in (" ", "%", "&", ",")):
        return True
    try:
        host_ascii = raw_host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return True
    if not _VALID_HOSTNAME_RE.match(host_ascii):
        return True

    host_clean = host_ascii.removeprefix("www.")
    path_low = (parsed.path or "").lower()
    q_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)

    # Google Maps links
    if host_clean.startswith("maps.google.") or host_clean == "maps.app.goo.gl":
        return True
    if (host_clean == "goo.gl" or host_clean.startswith("google.")) and path_low.startswith("/maps"):
        return True

    # Luma generic category pages (lu.ma/*?k=t or luma.com/*?k=t)
    if host_clean in {"lu.ma", "luma.com"} and any(k.lower() == "k" and v.lower() == "t" for k, v in q_pairs):
        return True

    # Entlaq research reports (non-opportunity)
    if (host_clean == "entlaq.com" or host_clean.endswith(".entlaq.com")) and (
        path_low == "/research" or path_low.startswith("/research/")
    ):
        return True

    # Fintech Egypt non-program pages (podcast, webinar, get-inspired)
    if (host_clean == "fintech-egypt.com" or host_clean.endswith(".fintech-egypt.com")) and _FINTECH_EGYPT_NOISE_PATH_RE.search(
        path_low
    ):
        return True

    # University admin/hotel/library/template noise
    if host_clean == "digitalibrary.bsu.edu.eg" or host_clean == "ccm.mans.edu.eg":
        return True
    if host_clean == "bsu.edu.eg" or host_clean.endswith(".bsu.edu.eg"):
        if any(k.lower() == "cat_id" and v.strip() == "298" for k, v in q_pairs):
            return True
        if _BSU_NOISE_TEXT_RE.search(text or ""):
            return True

    return False


def _parse_iso_date_prefix(raw: str | None) -> date | None:
    if not raw:
        return None
    m = re.search(r"(\d{4}-\d{2}-\d{2})", str(raw))
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _http_get(
    url: str,
    timeout: int = 12,
    accept: str = "*/*",
    max_bytes: int = 1_500_000,
    insecure_tls: bool = False,
) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
        },
    )
    ctx = ssl._create_unverified_context() if insecure_tls else None
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read(max_bytes)


# ===================== 1. Devpost Expanded API =====================

def fetch_devpost_expanded(canonicalize_url, exclude_keywords: list[str] | None = None) -> dict[str, Any]:
    """Fetch ALL open online hackathons from Devpost (up to 12 pages, stops early when empty)."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    errors: list[str] = []
    excl = [k.lower() for k in (exclude_keywords or []) if k]

    for page in range(1, 13):
        url = f"https://devpost.com/api/hackathons?challenge_type[]=online&status[]=open&page={page}"
        try:
            raw = _http_get(url, timeout=12, accept="application/json")
            payload = json.loads(raw.decode("utf-8", errors="ignore"))
            hackathons = payload.get("hackathons", [])
            if not hackathons:
                break
            for h in hackathons:
                if h.get("invite_only"):
                    continue
                if str(h.get("open_state", "")).lower() != "open":
                    continue
                h_url = str(h.get("url", "")).strip()
                canon = canonicalize_url(h_url)
                if not canon or canon in seen:
                    continue
                title = str(h.get("title", "")).strip()
                themes_list = [t.get("name", "") for t in (h.get("themes") or []) if t.get("name")]
                themes_str = ", ".join(themes_list)
                blob = f"{title} {themes_str}".lower()
                if any(ex in blob for ex in excl):
                    continue

                seen.add(canon)
                prize = _strip_html(str(h.get("prize_amount", "")))
                dates = str(h.get("submission_period_dates", "")).strip()
                time_left = str(h.get("time_left_to_submission", "")).strip()
                org = str(h.get("organization_name", "")).strip()
                regs = h.get("registrations_count", 0)
                snippet = (
                    f"Org: {org} | Dates: {dates} ({time_left}) | "
                    f"Prizes: {prize or 'N/A'} | Regs: {regs} | Themes: {themes_str}"
                )
                items.append({
                    "source": "Devpost API (All Online Open)",
                    "track_hint": "hackathon_api",
                    "worker": "hackathons",
                    "title": title,
                    "url": h_url,
                    "canonical_url": canon,
                    "published_raw": dates,
                    "snippet": snippet[:340],
                })
        except Exception as exc:
            errors.append(f"p{page}: {exc}")
            break

    return {
        "name": "Devpost API (All Online Open)",
        "url": "https://devpost.com/api/hackathons?challenge_type[]=online&status[]=open",
        "vertical": "tech",
        "worker": "hackathons",
        "ok": bool(items),
        "items": items,
        "error": "; ".join(errors) if (errors and not items) else None,
    }


# ===================== 2. GDG Egypt Live API =====================

def fetch_gdg_egypt_api(canonicalize_url) -> dict[str, Any]:
    """Fetch all live GDG & GDG-on-Campus events across Egypt via official GDG Community API."""
    url = "https://gdg.community.dev/api/event_slim/?status=Live"
    try:
        raw = _http_get(url, timeout=15, accept="application/json", max_bytes=3_000_000)
        payload = json.loads(raw.decode("utf-8", errors="ignore"))
        results = payload.get("results", [])
        items: list[dict[str, Any]] = []
        seen: set[str] = set()

        for ev in results:
            if ev.get("is_hidden"):
                continue
            tz = str(ev.get("event_timezone") or "").lower()
            chapter = str(ev.get("chapter_title") or "")
            if "africa/cairo" not in tz and not EGYPT_CHAPTER_RE.search(chapter):
                continue

            ev_url = str(ev.get("static_url") or ev.get("custom_tickets_url") or "").strip()
            canon = canonicalize_url(ev_url)
            if not canon or canon in seen:
                continue
            seen.add(canon)

            title = str(ev.get("title") or "").strip()
            start_dt = str(ev.get("start_date") or "")[:10]
            virtual = bool(ev.get("is_virtual_event"))
            mode = "أونلاين" if virtual else "حضوري في مصر"
            desc = _strip_html(str(ev.get("description_short") or ""))[:220]
            snippet = f"Chapter: {chapter} | Date: {start_dt} | Mode: {mode} | {desc}"

            items.append({
                "source": "GDG Egypt Live API",
                "track_hint": "egypt_event",
                "vertical": "tech",
                "worker": "egypt_events",
                "title": f"{title} ({chapter})" if chapter and chapter.lower() not in title.lower() else title,
                "url": ev_url,
                "canonical_url": canon,
                "published_raw": start_dt,
                "snippet": snippet[:340],
            })

        return {"name": "GDG Egypt Live API", "url": url, "vertical": "tech", "worker": "egypt_events", "ok": True, "items": items, "error": None}
    except Exception as exc:
        return {"name": "GDG Egypt Live API", "url": url, "vertical": "tech", "worker": "egypt_events", "ok": False, "items": [], "error": str(exc)[:140]}


# ===================== 3. MLH Official Season Schedule (Markdown API) =====================

def fetch_mlh_events(canonicalize_url) -> dict[str, Any]:
    """
    Extract upcoming Digital / Hybrid / Egypt hackathons from MLH's official Markdown season feed
    (https://www.mlh.com/seasons/<year>/events.md).
    """
    now = datetime.now(CAIRO_TZ)
    # MLH seasons run July -> June (e.g. Dec 2026 belongs to the 2027 season)
    season_year = now.year + 1 if now.month >= 7 else now.year
    md_url = f"https://www.mlh.com/seasons/{season_year}/events.md"
    source_name = f"MLH {season_year} Season"

    try:
        md_text = _http_get(md_url, timeout=14, accept="text/markdown,text/plain,*/*").decode("utf-8", errors="ignore")
        items: list[dict[str, Any]] = []
        seen: set[str] = set()

        # Focus only on the "## Upcoming Events" section (stop before "## Past Events")
        upcoming_section = md_text
        past_idx = md_text.find("## Past Events")
        if past_idx != -1:
            upcoming_section = md_text[:past_idx]

        # Match markdown table rows: | [Title](https://www.mlh.com/events/slug.md) | Dates | Location | Format |
        row_re = re.compile(
            r"^\|\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$",
            re.M,
        )
        for m in row_re.finditer(upcoming_section):
            title = m.group(1).strip()
            raw_url = m.group(2).strip()
            dates_txt = m.group(3).strip()
            loc_txt = m.group(4).strip()
            fmt_txt = m.group(5).strip()

            # Keep Digital / Hybrid / Online / Global / Egypt events
            check_blob = f"{loc_txt} {fmt_txt}".lower()
            is_accessible = any(
                k in check_blob
                for k in ("digital", "online", "virtual", "hybrid", "worldwide", "everywhere", "egypt", "cairo")
            )
            if not is_accessible:
                continue

            # Convert .md alternate link to clean human-facing webpage URL
            clean_url = re.sub(r"\.md$", "", raw_url)
            canon = canonicalize_url(clean_url)
            if not canon or canon in seen:
                continue
            seen.add(canon)

            worker = "egypt_events" if "egypt" in check_blob or "cairo" in check_blob else "hackathons"
            items.append({
                "source": source_name,
                "track_hint": "hackathon_api",
                "vertical": "tech",
                "worker": worker,
                "title": title,
                "url": clean_url,
                "canonical_url": canon,
                "published_raw": dates_txt,
                "snippet": f"MLH {season_year} | Dates: {dates_txt} | Location: {loc_txt} | Format: {fmt_txt}"[:320],
            })

        return {
            "name": source_name,
            "url": f"https://www.mlh.com/seasons/{season_year}/events",
            "vertical": "tech",
            "worker": "hackathons",
            "ok": True,
            "items": items[:40],
            "error": None,
        }
    except Exception as exc:
        return {
            "name": source_name,
            "url": md_url,
            "vertical": "tech",
            "worker": "hackathons",
            "ok": False,
            "items": [],
            "error": str(exc)[:140],
        }


# ===================== 4. Egyptian & Global Portals (JSON-LD + Clean Anchors + Hash Diff + Optional Playwright) =====================

class _AnchorExtractor(HTMLParser):
    """Extract (href, clean_text) from <a> tags while skipping inline <script>, <style>, <svg>, <noscript>."""

    SKIP_TAGS = {"script", "style", "svg", "noscript"}

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._buf: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth += 1
            return
        if t == "a" and self._skip_depth == 0:
            for k, v in attrs:
                if k.lower() == "href" and v:
                    self._href = v.strip()
                    self._buf = []
                    break

    def handle_data(self, data: str) -> None:
        if self._href is not None and self._skip_depth == 0:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t == "a" and self._href is not None:
            text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
            if text:
                self.links.append((self._href, text))
            self._href = None
            self._buf = []


def _extract_jsonld_events(
    html_text: str,
    base_url: str,
    source_name: str,
    track_hint: str,
    worker: str,
    canonicalize_url,
    today: date,
    exclude_keywords: list[str] | None = None,
    rules: rr.RuleSet | None = None,
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    excl = [k.lower() for k in (exclude_keywords or []) if k]
    ruleset = rules or rr.get_rules("tech")
    scripts = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        re.S | re.I,
    )

    def walk(obj: Any) -> None:
        if isinstance(obj, list):
            for el in obj:
                walk(el)
            return
        if not isinstance(obj, dict):
            return
        if "@graph" in obj:
            walk(obj["@graph"])
        if "itemListElement" in obj:
            walk(obj["itemListElement"])
        if "item" in obj and isinstance(obj["item"], dict):
            walk(obj["item"])
        otype = obj.get("@type", "")
        types = [t.lower() for t in otype] if isinstance(otype, list) else [str(otype).lower()]
        if any("event" in t for t in types):
            title = _strip_html(str(obj.get("name") or ""))
            ev_url = urllib.parse.urljoin(base_url, str(obj.get("url") or base_url))
            start = str(obj.get("startDate") or "")[:16]
            end = str(obj.get("endDate") or "")[:16]
            desc = _strip_html(str(obj.get("description") or ""))[:200]
            loc_obj = obj.get("location")
            loc_str = ""
            if isinstance(loc_obj, dict):
                loc_str = str(loc_obj.get("name") or "")
            elif isinstance(loc_obj, str):
                loc_str = loc_obj

            # Filter out past events cleanly when dates are parseable
            end_dt = _parse_iso_date_prefix(end)
            start_dt = _parse_iso_date_prefix(start)
            ref_dt = end_dt or start_dt
            if ref_dt is not None and ref_dt < today:
                return

            blob = f"{title} {desc} {ev_url}"
            if ruleset.is_spam(blob):
                return
            low_blob = blob.lower()
            if excl and any(ex in low_blob for ex in excl):
                return

            if title and ev_url and not is_portal_noise_url(ev_url, title):
                date_part = f"{start} -> {end}" if (start and end and end[:10] != start[:10]) else start
                found.append({
                    "source": source_name,
                    "track_hint": track_hint,
                    "worker": worker,
                    "title": title[:160],
                    "url": ev_url,
                    "canonical_url": canonicalize_url(ev_url),
                    "published_raw": start[:10] if start else "",
                    "snippet": f"[JSON-LD] Date: {date_part} | Loc: {loc_str} | {desc}"[:320],
                })

    for raw_json in scripts:
        try:
            walk(json.loads(raw_json.strip()))
        except Exception:
            continue
    return found


def _load_portal_hashes() -> dict[str, str]:
    if not PORTAL_HASHES_FILE.exists():
        return {}
    try:
        d = json.loads(PORTAL_HASHES_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_portal_hashes(hashes: dict[str, str]) -> None:
    PORTAL_HASHES_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(hashes, ensure_ascii=False, indent=2)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(PORTAL_HASHES_FILE.parent),
            prefix=f".{PORTAL_HASHES_FILE.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, PORTAL_HASHES_FILE)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _extract_portal_items(
    html_text: str,
    portal: dict[str, Any],
    canonicalize_url,
    today: date,
    exclude_keywords: list[str] | None = None,
) -> tuple[list[dict[str, Any]], set[str]]:
    name = str(portal.get("name", "Portal"))
    url = str(portal.get("url", ""))
    track_hint = str(portal.get("track_hint", "egypt_event"))
    worker = str(portal.get("worker", "egypt_events"))
    vertical = resolve_vertical(portal)
    ruleset = rr.get_rules(vertical)
    max_items = int(portal.get("max_items") or 30)
    excl = [k.lower() for k in (exclude_keywords or []) if k]

    # 1) Structured JSON-LD events (date & spam filtered)
    items = _extract_jsonld_events(
        html_text, url, name, track_hint, worker, canonicalize_url, today=today, exclude_keywords=excl, rules=ruleset
    )
    seen = {it["canonical_url"] for it in items if it.get("canonical_url")}

    # 2) Clean high-signal anchor links
    parser = _AnchorExtractor()
    try:
        parser.feed(html_text)
    except Exception:
        pass

    base_canon = canonicalize_url(url)
    is_eventbrite = "eventbrite." in url.lower()
    is_luma = "lu.ma/" in url.lower() or "luma.com/" in url.lower()
    is_university = track_hint == "egypt_university"

    for href, text in parser.links:
        clean_text = _strip_html(text)
        if len(clean_text) < 12 or len(clean_text) > 180:
            continue
        if ruleset.is_generic_link_text(clean_text):
            continue
        if ruleset.is_link_noise(href):
            continue
        combo = f"{clean_text} {href}"
        if ruleset.is_spam(combo):
            continue
        if ruleset.is_nav_noise(combo):
            continue
        low_combo = combo.lower()
        if excl and any(ex in low_combo for ex in excl):
            continue

        abs_url = urllib.parse.urljoin(url, href)
        if not abs_url.startswith(("http://", "https://")):
            continue
        if is_portal_noise_url(abs_url, clean_text):
            continue

        # Platform-specific precision filters
        if is_eventbrite and "/e/" not in abs_url.lower():
            continue
        if is_luma and any(seg in abs_url.lower() for seg in ("/discover", "/pricing", "/create", "/signin", "/help")):
            continue

        canon = canonicalize_url(abs_url)
        if not canon or canon in seen or canon == base_canon:
            continue

        # University portals must match signal on the link TEXT itself (not just domain/URL)
        # to prevent generic faculty/admin pages from flooding worker_egypt
        signal_target = clean_text if is_university else f"{clean_text} {abs_url}"
        if not ruleset.has_accept_signal(signal_target):
            continue

        seen.add(canon)
        items.append({
            "source": name,
            "track_hint": track_hint,
            "vertical": vertical,
            "worker": worker,
            "title": clean_text[:150],
            "url": abs_url,
            "canonical_url": canon,
            "published_raw": "",
            "snippet": f"[Portal: {name}] {clean_text[:220]}",
        })
        if len(items) >= max_items:
            break

    return items[:max_items], seen


def _render_via_venv(portals: list[dict[str, Any]]) -> dict[str, tuple[str | None, str | None]] | None:
    venv_py = STATE_DIR / ".venv" / "bin" / "python"
    pw_script = STATE_DIR / "radar_playwright.py"
    if not venv_py.exists() or not pw_script.exists():
        return None
    try:
        proc = subprocess.run(
            [str(venv_py), str(pw_script), "--batch", "-"],
            input=json.dumps(portals, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=240,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            err_msg = (proc.stderr or f"exit {proc.returncode}")[:120]
            return {str(p.get("url", "")): (None, f"playwright_subprocess_error: {err_msg}") for p in portals}
        raw_map = json.loads(proc.stdout)
        return {
            u: (pair[0] if isinstance(pair, list) and len(pair) >= 2 else None, pair[1] if isinstance(pair, list) and len(pair) >= 2 else "bad_payload")
            for u, pair in raw_map.items()
        }
    except Exception as exc:
        return {str(p.get("url", "")): (None, f"playwright_subprocess_exc: {str(exc)[:110]}") for p in portals}


def fetch_egypt_portals(canonicalize_url, exclude_keywords: list[str] | None = None) -> list[dict[str, Any]]:
    """
    Fetch verified Egyptian & Global portals in parallel with JSON-LD + Clean Anchor extraction
    + Content-Hash diffing + optional Playwright rendering for JS-heavy/WAF portals.
    """
    if not SOURCES_EGYPT_FILE.exists():
        return []
    try:
        portals = json.loads(SOURCES_EGYPT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []

    today = datetime.now(CAIRO_TZ).date()
    prev_hashes = _load_portal_hashes()
    new_hashes = dict(prev_hashes)

    http_portals = [p for p in portals if str(p.get("render", "http")).lower() != "playwright"]
    pw_portals = [p for p in portals if str(p.get("render", "http")).lower() == "playwright"]

    def fetch_one_http(p: dict[str, Any]) -> tuple[dict[str, Any], str | None, str | None]:
        name = str(p.get("name", "Portal"))
        url = str(p.get("url", ""))
        insecure_tls = bool(p.get("insecure_tls", False))
        vertical = resolve_vertical(p)
        worker = str(p.get("worker", "egypt_events"))
        try:
            html_bytes = None
            last_exc: Exception | None = None
            for attempt in range(2):
                try:
                    html_bytes = _http_get(
                        url,
                        timeout=16 if attempt == 0 else 20,
                        accept="text/html,*/*;q=0.8",
                        max_bytes=1_200_000,
                        insecure_tls=insecure_tls,
                    )
                    break
                except Exception as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.8)
            if html_bytes is None:
                raise last_exc or RuntimeError("Portal fetch failed")
            html_text = html_bytes.decode("utf-8", errors="ignore")
            items, seen = _extract_portal_items(html_text, p, canonicalize_url, today, exclude_keywords)

            sig_blob = "|".join(sorted(seen))
            digest_hash = hashlib.sha256(sig_blob.encode("utf-8")).hexdigest()[:16]
            changed = prev_hashes.get(url) != digest_hash

            return (
                {
                    "name": name,
                    "url": url,
                    "vertical": vertical,
                    "worker": worker,
                    "ok": True,
                    "changed": changed,
                    "items": items,
                    "error": None,
                },
                url,
                digest_hash,
            )
        except urllib.error.HTTPError as exc:
            is_blocked = exc.code in {401, 403, 429}
            return (
                {
                    "name": name,
                    "url": url,
                    "vertical": vertical,
                    "worker": worker,
                    "ok": False,
                    "changed": False,
                    "blocked": is_blocked,
                    "evidence_status": "UNVERIFIED_BLOCKED" if is_blocked else "ERROR",
                    "items": [],
                    "error": f"HTTP {exc.code} Forbidden / Anti-Bot Protection" if is_blocked else f"HTTP {exc.code}",
                },
                None,
                None,
            )
        except Exception as exc:
            err_s = str(exc)[:140]
            is_timeout = "timed out" in err_s.lower() or "timeout" in err_s.lower()
            return (
                {
                    "name": name,
                    "url": url,
                    "vertical": vertical,
                    "worker": worker,
                    "ok": False,
                    "changed": False,
                    "blocked": is_timeout,
                    "evidence_status": "UNVERIFIED_BLOCKED" if is_timeout else "ERROR",
                    "items": [],
                    "error": err_s,
                },
                None,
                None,
            )

    results: list[dict[str, Any]] = []
    if http_portals:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(10, len(http_portals))) as pool:
            for res, u, h in pool.map(fetch_one_http, http_portals):
                results.append(res)
                if u and h:
                    new_hashes[u] = h

    # Optional Playwright batch for JS-rendered / WAF portals (native or via .venv bridge)
    if pw_portals:
        try:
            import radar_playwright as rpw  # type: ignore
        except Exception:
            rpw = None

        rendered_map: dict[str, tuple[str | None, str | None]] | None = None
        if rpw is not None and rpw.is_available():
            rendered_map = rpw.fetch_rendered_batch(pw_portals)
        else:
            rendered_map = _render_via_venv(pw_portals)

        if rendered_map is not None:
            for p in pw_portals:
                name = str(p.get("name", "Portal"))
                url = str(p.get("url", ""))
                vertical = resolve_vertical(p)
                worker = str(p.get("worker", "egypt_events"))
                html_text, err = rendered_map.get(url, (None, "no_result"))
                if html_text:
                    items, seen = _extract_portal_items(html_text, p, canonicalize_url, today, exclude_keywords)
                    sig_blob = "|".join(sorted(seen))
                    digest_hash = hashlib.sha256(sig_blob.encode("utf-8")).hexdigest()[:16]
                    changed = prev_hashes.get(url) != digest_hash
                    new_hashes[url] = digest_hash
                    results.append({
                        "name": name,
                        "url": url,
                        "vertical": vertical,
                        "worker": worker,
                        "ok": True,
                        "changed": changed,
                        "items": items,
                        "error": None,
                        "renderer": "playwright",
                    })
                else:
                    results.append({
                        "name": name,
                        "url": url,
                        "vertical": vertical,
                        "worker": worker,
                        "ok": False,
                        "changed": False,
                        "items": [],
                        "error": err or "playwright_failed",
                        "optional": bool(p.get("optional", True)),
                        "renderer": "playwright",
                    })
        else:
            for p in pw_portals:
                results.append({
                    "name": str(p.get("name", "Portal")),
                    "url": str(p.get("url", "")),
                    "vertical": resolve_vertical(p),
                    "worker": str(p.get("worker", "egypt_events")),
                    "ok": False,
                    "skipped": True,
                    "optional": True,
                    "changed": False,
                    "items": [],
                    "error": "Playwright غير مثبت (اختياري — فعّله بـ .venv)",
                    "renderer": "playwright",
                })

    _save_portal_hashes(new_hashes)
    return results


# ===================== 5. Public Telegram Channels Reader (t.me/s/) =====================

class _TelegramMsgParser(HTMLParser):
    """Extract clean text and external hrefs from a Telegram message HTML chunk."""

    def __init__(self) -> None:
        super().__init__()
        self._in_msg = False
        self._msg_depth = 0
        self.text_parts: list[str] = []
        self.ext_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "div" and not self._in_msg and "tgme_widget_message_text" in attr_map.get("class", ""):
            self._in_msg = True
            self._msg_depth = 1
            return
        if self._in_msg:
            if t == "div":
                self._msg_depth += 1
            elif t == "br":
                self.text_parts.append(" ")
            elif t == "a":
                href = attr_map.get("href", "").strip()
                if href.startswith(("http://", "https://")) and "t.me/" not in href.lower():
                    self.ext_links.append(href)

    def handle_data(self, data: str) -> None:
        if self._in_msg:
            self.text_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._in_msg and tag.lower() == "div":
            self._msg_depth -= 1
            if self._msg_depth <= 0:
                self._in_msg = False

    def result(self) -> tuple[str, list[str]]:
        clean = re.sub(r"\s+", " ", html.unescape("".join(self.text_parts))).strip()
        return clean, self.ext_links


def load_telegram_channels() -> list[tuple[str, str]]:
    """
    Parse telegram_channels.txt supporting either:
      channel_username
      channel_username:events|institutions|internships|hackathons|incubators|grants|egypt|founders|auto
    Returns list of (channel_username, worker_route).
    """
    if not TELEGRAM_CHANNELS_FILE.exists():
        return []
    chans: list[tuple[str, str]] = []
    seen: set[str] = set()
    route_aliases = {
        "events": "egypt_events",
        "institutions": "egypt_institutions",
        "internships": "internships",
        "hackathons": "hackathons",
        "incubators": "incubators",
        "grants": "grants",
        "egypt_events": "egypt_events",
        "egypt_institutions": "egypt_institutions",
        "egypt": "egypt_events",
        "founders": "incubators",
        "auto": "auto",
    }
    for raw in TELEGRAM_CHANNELS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Strip inline comment
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        route = "auto"
        if ":" in line and not line.lower().startswith(("http://", "https://")):
            left, right = line.rsplit(":", 1)
            r_key = right.strip().lower()
            if r_key in route_aliases:
                line = left.strip()
                route = route_aliases[r_key]
        line = re.sub(r"^https?://(t\.me|telegram\.me)/(s/)?", "", line, flags=re.I)
        line = line.lstrip("@").split("/")[0].strip()
        if re.fullmatch(r"[A-Za-z0-9_]{4,64}", line) and line.lower() not in seen:
            seen.add(line.lower())
            chans.append((line, route))
    return chans


INTERNSHIP_POST_RE = re.compile(
    r"(\bintern(ship)?s?\b|\btrainee\b|\bsummer\s+training\b|تدريب\s*صيفي|تدريب\s*عملي|تدريب\s*طلاب)",
    re.IGNORECASE,
)
GRANT_POST_RE = re.compile(
    r"(\bscholarship\b|\bfellowship\b|\bgrant\b|منحة|منح|زمالة)",
    re.IGNORECASE,
)


def _route_telegram_post(route: str, text: str) -> str:
    if route != "auto":
        return route
    if HACKATHON_POST_RE.search(text):
        return "hackathons"
    if INTERNSHIP_POST_RE.search(text):
        return "internships"
    if GRANT_POST_RE.search(text):
        return "grants"
    if EGYPT_POST_RE.search(text):
        return "egypt_events"
    return "grants"


def fetch_telegram_channels(
    canonicalize_url,
    lookback_days: int = 14,
    exclude_keywords: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Read recent posts from public Telegram channels listed in telegram_channels.txt via https://t.me/s/<ch>."""
    channels = load_telegram_channels()
    if not channels:
        return []

    cutoff = datetime.now(CAIRO_TZ) - timedelta(days=lookback_days)
    excl = [k.lower() for k in (exclude_keywords or []) if k]

    def fetch_one_channel(entry: tuple[str, str]) -> dict[str, Any]:
        ch, route = entry
        url = f"https://t.me/s/{ch}"
        ruleset = rr.get_rules(DEFAULT_VERTICAL_BY_WORKER.get(route, "tech"))
        try:
            body = _http_get(url, timeout=12, accept="text/html", max_bytes=600_000).decode("utf-8", errors="ignore")
            items: list[dict[str, Any]] = []
            seen: set[str] = set()

            blocks = re.split(r'<div[^>]+class="[^"]*tgme_widget_message_wrap[^"]*"', body)[1:]
            for blk in blocks[-25:]:
                post_m = re.search(r'data-post="([^"]+)"', blk)
                post_ref = post_m.group(1) if post_m else ""
                post_url = f"https://t.me/{post_ref}" if post_ref else url

                dt_m = re.search(r'<time[^>]+datetime="([^"]+)"', blk)
                pub_iso = dt_m.group(1) if dt_m else ""
                if pub_iso:
                    try:
                        pdt = datetime.fromisoformat(pub_iso.replace("Z", "+00:00")).astimezone(CAIRO_TZ)
                        if pdt < cutoff:
                            continue
                    except Exception:
                        pass

                mp = _TelegramMsgParser()
                try:
                    mp.feed(blk)
                except Exception:
                    continue
                clean_text, ext_links = mp.result()
                if len(clean_text) < 25 or not ruleset.has_accept_signal(clean_text):
                    continue
                if ruleset.is_spam(clean_text):
                    continue
                low_txt = clean_text.lower()
                if excl and any(ex in low_txt for ex in excl):
                    continue

                good_ext = [u for u in ext_links if not ruleset.is_link_noise(u) and not is_portal_noise_url(u, clean_text)]
                target_url = good_ext[0] if good_ext else post_url
                if is_portal_noise_url(target_url, clean_text):
                    continue
                canon = canonicalize_url(target_url)
                if not canon or canon in seen:
                    continue
                seen.add(canon)

                first_line = re.split(r"[\n\.!؟\|]", clean_text)[0][:120].strip() or clean_text[:120]
                worker = _route_telegram_post(route, clean_text)
                items.append({
                    "source": f"Telegram @{ch}",
                    "track_hint": "telegram_channel",
                    "vertical": DEFAULT_VERTICAL_BY_WORKER.get(worker, "tech"),
                    "worker": worker,
                    "title": first_line,
                    "url": target_url,
                    "canonical_url": canon,
                    "published_raw": pub_iso[:10],
                    "snippet": f"[@{ch}] {clean_text[:280]}",
                })

            return {
                "name": f"Telegram @{ch}",
                "url": url,
                "vertical": DEFAULT_VERTICAL_BY_WORKER.get(route, "tech"),
                "worker": route,
                "ok": True,
                "items": items,
                "error": None,
            }
        except Exception as exc:
            return {
                "name": f"Telegram @{ch}",
                "url": url,
                "vertical": DEFAULT_VERTICAL_BY_WORKER.get(route, "tech"),
                "worker": route,
                "ok": False,
                "items": [],
                "error": str(exc)[:140],
            }

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(channels))) as pool:
        return list(pool.map(fetch_one_channel, channels))
