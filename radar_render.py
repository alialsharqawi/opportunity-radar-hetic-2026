#!/usr/bin/env python3
"""
Deterministic Self-Contained RTL HTML Report Renderer for Egypt Opportunity Radar v6.0.
Zero external dependencies (Python 3.10+ standard library only).
"""

from __future__ import annotations

import html
import json
from typing import Any

TRACK_LABELS: dict[str, str] = {
    "1": "Track 1: AI & Tech Hackathons",
    "2": "Track 2: Incubators & Pre-Seed",
    "3": "Track 3: Fellowships & Founders",
    "4": "Track 4: Grants & Cloud Credits",
    "5": "Track 5: Summits & Pitch Events",
}

TRACK_LABELS_AR: dict[str, str] = {
    "1": "المسار 1: مسابقات وهاكاثونات AI & Tech",
    "2": "المسار 2: حاضنات وما قبل التأسيس",
    "3": "المسار 3: زمالات ومعسكرات ومؤسسين",
    "4": "المسار 4: منح وCloud Credits ومطورين",
    "5": "المسار 5: مؤتمرات وفعاليات تشبيك وPitch",
}

TRACK_SHORT: dict[str, str] = {
    "1": "AI & Tech Hackathons",
    "2": "Incubators & Pre-Seed",
    "3": "Fellowships & Founders",
    "4": "Grants & Cloud Credits",
    "5": "Summits & Pitch",
}

GOV_EN_LABELS: dict[str, str] = {
    "alexandria": "Alexandria",
    "aswan": "Aswan",
    "cairo": "Cairo",
    "dakahlia": "Dakahlia",
    "egypt": "Egypt",
    "giza": "Giza",
    "online": "Online",
    "qalyubia": "Qalyubia",
    "red_sea": "Red Sea",
    "suez": "Suez",
}

_PHRASE_EN_MAP: tuple[tuple[str, str], ...] = (
    ("⚠️ مؤهل بشروط", "⚠️ Conditional"),
    ("✅ مؤهل بالكامل", "✅ Eligible"),
    ("فردي أو فريق مؤسس (طلب واحد لكل شركة ناشئة)", "Solo or Founding Team (1 per startup)"),
    ("فردي أو فريق مؤسس", "Solo or Founding Team"),
    ("فردي أو فريق طلابي", "Solo or Student Team"),
    ("فردي أو فريق (تحقق في Devpost)", "Solo or Team (verify on Devpost)"),
    ("فردي أو فريق (أي حجم)", "Solo or Team (any size)"),
    ("فردي أو فريق (2–4 طلاب جامعة)", "Solo or Team (2–4 undergrads)"),
    ("فردي أو فريق (2–4 طلاب)", "Solo or Team (2–4 students)"),
    ("فردي أو فريق (1–4 طلاب)", "Solo or Team (1–4 students)"),
    ("فردي أو فريق", "Solo or Team"),
    ("فردي أو ثنائي", "Solo or Duo"),
    ("فردي / مؤسس", "Solo / Founder"),
    ("فردي", "Solo"),
    ("لا يشترط مشروعاً", "No prior project required"),
    ("بدون خبرة سابقة", "No prior experience"),
    ("خلال الهاكاثون", "during hackathon"),
    ("بناء برمجي حقيقي جديد", "New Software Build"),
    ("بناء جديد", "New Build"),
    ("فكرة أو نموذج أولي", "Idea or Prototype"),
    ("فكرة أو MVP", "Idea or MVP"),
    ("أونلاين عالمي", "Online · Global"),
    ("أونلاين (مصر وعالمي)", "Online (Regional & Global)"),
    ("أونلاين (مصر)", "Online (Egypt)"),
    ("أونلاين", "Online"),
    ("غير محدد", "Unspecified"),
)


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


def _bidi_html(val: Any, block_if_long: bool = False) -> str:
    """Wrap scraped content in an isolated bidi element so EN labels and AR prose never scramble."""
    s = str(val if val is not None else "")
    if not s:
        return ""
    if _has_arabic(s):
        if block_if_long and len(s) >= 35:
            return f'<span class="bidi-block-rtl" dir="rtl" lang="ar">{_esc(s)}</span>'
        return f'<bdi class="bidi-rtl" dir="rtl" lang="ar">{_esc(s)}</bdi>'
    return f'<bdi class="bidi-ltr" dir="ltr">{_esc(s)}</bdi>'


def _translate_recurrence(raw: str) -> tuple[str, str]:
    ar = raw.strip()
    low = ar.lower()
    if "دائم" in low or "مفتوح" in low:
        return "♾️ Rolling", ar
    if "نادر" in low or "مرة واحدة" in low:
        return "💎 Rare Opportunity", ar
    if "موسمي" in low:
        return "🔁 Seasonal", ar
    if "سنوي" in low:
        return "🔁 Annual", ar
    if "شهري" in low:
        return "🔁 Monthly", ar
    if "أسبوعي" in low:
        return "🔁 Weekly", ar
    if "ربع سنوي" in low:
        return "🔁 Quarterly", ar
    return (ar if not _has_arabic(ar) else "🔁 Periodic"), ar


def _translate_phrase_en(val: Any) -> str:
    s = str(val if val is not None else "").strip()
    if not s:
        return ""
    out = s
    for ar_pat, en_rep in _PHRASE_EN_MAP:
        if ar_pat in out:
            out = out.replace(ar_pat, en_rep)
    out = (
        out.replace("طلاب جامعة", "university students")
        .replace("طلاب", "students")
        .replace("أعضاء", "members")
        .replace("مع كود وفيديو ديمو", "with code & demo video")
        .replace("شركة مسجلة", "Registered startup")
        .replace("أو ", "or ")
        .replace("يشمل مصر", "open internationally")
    )
    return out


def _format_cairo_time(raw: str) -> str:
    """Convert 2026-12-16_01-50 into clean 2026-12-16 · 01:50 for LTR bdi display."""
    s = str(raw or "").strip()
    if "_" in s:
        dpart, tpart = s.split("_", 1)
        tpart = tpart.replace("-", ":")
        return f"{dpart} · {tpart}"
    return s


def _is_mostly_arabic(text: str) -> bool:
    ar = sum(1 for ch in text if "\u0600" <= ch <= "\u06FF")
    lat = sum(1 for ch in text if ("a" <= ch.lower() <= "z"))
    return ar >= lat


def _infer_evidence_status(opp: dict[str, Any]) -> tuple[str, str, str]:
    """Return (status_code, badge_css_class, human_label) without fabricating blocked details."""
    ev_raw = str(opp.get("evidence_status") or "").strip().upper()
    link_chk = opp.get("link_check") if isinstance(opp.get("link_check"), dict) else {}
    if ev_raw == "UNVERIFIED_BLOCKED" or link_chk.get("blocked") or link_chk.get("http_status") in {401, 403, 429}:
        return "UNVERIFIED_BLOCKED", "badge-ev-blocked", "Blocked · Manual Check"
    elig_lvl = str(opp.get("eligibility_level") or "")
    if ev_raw == "CONDITIONAL" or "⚠️" in elig_lvl or opp.get("needs_review") or opp.get("owner_fit_bucket") == "near_miss":
        return "Conditional", "badge-ev-cond", "Conditional"
    return "Verified", "badge-ev-ok", "Verified"


def _build_risk_note(opp: dict[str, Any], ev_code: str) -> str:
    """Concise 'Why You Might Skip' / critical-thinking red-flag callout for every card."""
    if ev_code == "UNVERIFIED_BLOCKED":
        link_chk = opp.get("link_check") if isinstance(opp.get("link_check"), dict) else {}
        reason = str(opp.get("block_reason") or link_chk.get("block_reason") or link_chk.get("error") or "HTTP 403 / WAF block")
        return f"Source blocked automated verification ({reason}). Confirm deadline and rules manually before investing time."
    benefits = str(opp.get("benefits") or "").lower()
    if "$0" in benefits or "non-cash" in benefits or "بدون جوائز مالية" in benefits or "badge" in benefits:
        return "$0 / non-cash award detected — weigh networking or portfolio ROI against build hours."
    flags = opp.get("eligibility_flags") if isinstance(opp.get("eligibility_flags"), dict) else {}
    if flags.get("requires_company") is True:
        return "Requires a registered legal company — verify co-founder entity eligibility before applying."
    if flags.get("undergrad") is False:
        return "Not open to current undergraduates (graduates/PhD only)."
    if flags.get("is_free") is False:
        return "Paid registration/entry fee — verify cost-to-ROI before committing."
    dleft = opp.get("days_left")
    if isinstance(dleft, int) and 0 <= dleft <= 3:
        return f"Very tight deadline ({dleft} day(s) left) — high rush risk if prototype is not ready."
    if str(opp.get("deadline") or "").lower() == "rolling":
        return "Rolling intake — confirm the current cohort is actively accepting submissions."
    if "⚠️" in str(opp.get("eligibility_level") or ""):
        return f"Conditional eligibility ({opp.get('eligibility_notes') or 'check fine print'}) — verify restrictions first."
    return "Confirm IP terms, team size rules, and effort-to-ROI before committing."


SOURCE_AR_LABELS: dict[str, str] = {
    "GDG Egypt Live API": "فعاليات GDG مصر",
    "Luma Cairo": "فعاليات Luma القاهرة",
    "Luma Alexandria": "فعاليات Luma الإسكندرية",
    "Eventbrite Cairo Tech": "Eventbrite تقنية القاهرة",
    "Eventbrite Cairo Science & Tech": "Eventbrite علوم وتقنية (القاهرة)",
    "Eventbrite Alexandria Tech": "Eventbrite تقنية الإسكندرية",
    "Eventbrite Alexandria Science & Tech": "Eventbrite علوم وتقنية (الإسكندرية)",
    "Eventbrite Cairo Business": "Eventbrite بيزنس وريادة (القاهرة)",
    "Eventbrite Alexandria Business": "Eventbrite بيزنس وريادة (الإسكندرية)",
    "Startup Grind Cairo": "Startup Grind القاهرة",
    "AUC Venture Lab (V-Lab)": "حاضنة AUC V-Lab",
    "AUC Events Calendar": "فعاليات الجامعة الأمريكية AUC",
    "Falak Startups": "مسرّعة Falak Startups",
    "Entlaq Egypt": "مبادرة Entlaq مصر",
    "FinTech Egypt (CBE)": "FinTech Egypt (البنك المركزي)",
    "Startup Factory Egypt": "مسرّعة Startup Factory مصر",
    "INJAZ Egypt": "برامج INJAZ مصر",
    "Endeavor Egypt": "برامج Endeavor مصر",
    "For9a Opportunities (EN)": "منصة فرصة For9a (EN)",
    "For9a Opportunities (AR)": "منصة فرصة For9a (AR)",
    "Meetup Egypt": "Meetup مجتمعات مصر",
    "Career 180 Events": "Career 180 مصر",
    "Techne Egypt": "قمة وفعاليات Techne مصر",
    "Cairo ICT": "معرض ومؤتمر Cairo ICT",
    "NTI Programs & Training": "المعهد القومي للاتصالات NTI",
    "GovTech Innovation Lab Egypt": "معمل GovTech مصر",
    "IEEE Egypt Section Events": "IEEE مصر",
    "Nile University IECC": "جامعة النيل (IECC)",
    "Ain Shams Innovation Sector": "ابتكار عين شمس",
    "BUE Events": "فعاليات الجامعة البريطانية BUE",
    "MUST Events": "فعاليات جامعة MUST",
    "Zewail City Events": "مدينة زويل للعلوم والتكنولوجيا",
    "GUC Portal": "الجامعة الألمانية GUC",
    "Cairo University": "جامعة القاهرة",
    "AASTMT Events": "الأكاديمية العربية AASTMT",
    "Alexandria University Conferences": "جامعة الإسكندرية (مؤتمرات وورش)",
    "Benha University (Qalyubia)": "جامعة بنها (القليوبية)",
    "Zagazig University (Sharqia)": "جامعة الزقازيق (الشرقية)",
    "Menoufia University": "جامعة المنوفية",
    "Flat6Labs Events": "فعاليات Flat6Labs",
    "Devpost API (All Online Open)": "Devpost هاكاثونات مفتوحة",
    "MLH 2027 Season": "هاكاثونات MLH 2027",
    "Lablab AI Hackathons": "هاكاثونات Lablab AI",
    "DoraHacks Global": "هاكاثونات DoraHacks",
    "Devfolio Hackathons": "هاكاثونات Devfolio",
    "Hult Prize": "مسابقة Hult Prize",
    "VC4A Programs": "برامج وحاضنات VC4A",
    "Opportunities Corners": "منح وزمالات عالمية",
    "After School Africa": "منح وفرص أفريقيا",
    "Wamda": "برامج ومبادرات Wamda",
    "Entrepreneur ME": "برامج Entrepreneur ME",
}


def _raw_source_priority(src: str) -> int:
    if src == "GDG Egypt Live API":
        return 0
    if src in {
        "Luma Cairo", "Luma Alexandria", "Eventbrite Cairo Tech", "Eventbrite Cairo Science & Tech",
        "Eventbrite Alexandria Tech", "Eventbrite Alexandria Science & Tech",
        "Eventbrite Cairo Business", "Eventbrite Alexandria Business", "Startup Grind Cairo",
        "Meetup Egypt", "Career 180 Events", "Techne Egypt", "Cairo ICT", "NTI Programs & Training",
        "GovTech Innovation Lab Egypt", "IEEE Egypt Section Events",
    } or src.startswith("Telegram @"):
        return 1
    if src in {
        "Devpost API (All Online Open)", "MLH 2027 Season", "Lablab AI Hackathons",
        "DoraHacks Global", "Devfolio Hackathons", "Hult Prize",
    }:
        return 2
    if src in {
        "AUC Venture Lab (V-Lab)", "AUC Events Calendar", "Falak Startups", "Entlaq Egypt",
        "FinTech Egypt (CBE)", "Startup Factory Egypt", "INJAZ Egypt", "Flat6Labs Events",
        "Nile University IECC", "Ain Shams Innovation Sector", "BUE Events", "MUST Events",
        "Zewail City Events", "GUC Portal", "Cairo University", "AASTMT Events",
        "Alexandria University Conferences", "Benha University (Qalyubia)",
        "Zagazig University (Sharqia)", "Menoufia University",
    }:
        return 3
    if src in {"VC4A Programs", "For9a Opportunities (EN)", "For9a Opportunities (AR)", "Opportunities Corners", "After School Africa"} or src.startswith("GAlert"):
        return 4
    return 5


def _norm_track(raw: Any) -> str:
    s = str(raw or "").strip()
    for ch in ("1", "2", "3", "4", "5"):
        if s == ch or s.startswith(ch):
            return ch
    low = s.lower()
    if any(k in low for k in ("hack", "مسابق", "هاكاثون", "comp")):
        return "1"
    if any(k in low for k in ("incub", "حاضن", "تأسيس", "accel")):
        return "2"
    if any(k in low for k in ("fellow", "زمال", "معسكر", "founder")):
        return "3"
    if any(k in low for k in ("grant", "credit", "منح", "مطور")):
        return "4"
    if any(k in low for k in ("conf", "summit", "event", "pitch", "مؤتمر", "فعالي")):
        return "5"
    return "1"


def _loc_tokens(location: str) -> str:
    low = location.lower()
    tokens: list[str] = []
    if any(k in low for k in (
        "مصر", "القاهرة", "الجيزة", "الإسكندرية", "المنوفية", "الشرقية", "القليوبية",
        "بنها", "الزقازيق", "شبين", "العاشر", "الأقصر",
        "egypt", "cairo", "alex", "giza", "menoufia", "menofia", "sharqia", "qalyubia", "benha", "zagazig",
    )):
        tokens.append("egypt")
    if any(k in low for k in ("أونلاين", "عالمي", "online", "global", "remote", "virtual")):
        tokens.append("online")
    if not tokens:
        tokens.append("online")
    return " ".join(tokens)


def _elig_token(level: str) -> str:
    if "⚠️" in level or "شروط" in level:
        return "conditional"
    return "full"


def _fit_class(score: int) -> str:
    if score >= 85:
        return "fit-high"
    if score >= 70:
        return "fit-med"
    return "fit-low"


def _days_label(deadline: str, days_left: int | None) -> tuple[str, str]:
    if days_left is None or deadline.lower() == "rolling":
        return '⏳ <span data-en="Always Open (Rolling)" data-ar="مفتوح دائماً (Rolling)">Always Open (Rolling)</span>', ""
    if days_left == 0:
        return f'⏳ <bdi dir="ltr">{_esc(deadline)}</bdi> · <strong data-en="Closes Today!" data-ar="يقفل اليوم!">Closes Today!</strong>', "deadline-urgent"
    if days_left == 1:
        return f'⏳ <bdi dir="ltr">{_esc(deadline)}</bdi> · <strong data-en="1 day left" data-ar="متبقي يوم واحد">1 day left</strong>', "deadline-urgent"
    if days_left == 2:
        return f'⏳ <bdi dir="ltr">{_esc(deadline)}</bdi> · <strong data-en="2 days left" data-ar="متبقي يومان">2 days left</strong>', "deadline-urgent"
    if days_left <= 7:
        return f'⏳ <bdi dir="ltr">{_esc(deadline)}</bdi> · <strong data-en="{days_left} days left" data-ar="متبقي {days_left} أيام">{days_left} days left</strong>', "deadline-urgent"
    if days_left <= 10:
        return f'⏳ <bdi dir="ltr">{_esc(deadline)}</bdi> · <strong data-en="{days_left} days left" data-ar="متبقي {days_left} أيام">{days_left} days left</strong>', ""
    return f'⏳ <bdi dir="ltr">{_esc(deadline)}</bdi> · <strong data-en="{days_left} days left" data-ar="متبقي {days_left} يوماً">{days_left} days left</strong>', ""


def _resolve_top_picks(
    opportunities: list[dict[str, Any]],
    raw_picks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Resolve agent-selected top_picks to actual opportunities, or auto-pick top 3 by fit_score."""
    non_rolling = [
        o for o in opportunities
        if o.get("days_left") is not None and o.get("user_status") != "dismissed"
    ]
    resolved: list[dict[str, Any]] = []
    used_ids: set[str] = set()

    for idx, p in enumerate(raw_picks[:3]):
        if not isinstance(p, dict):
            continue
        needle = str(p.get("url_or_title") or p.get("url") or p.get("title") or "").strip().lower()
        match = None
        if needle:
            for o in opportunities:
                if o.get("id") in used_ids:
                    continue
                if needle in str(o.get("url", "")).lower() or needle in str(o.get("title", "")).lower():
                    match = o
                    break
        if match:
            used_ids.add(match["id"])
            resolved.append({
                "rank": idx + 1,
                "opp": match,
                "tag": str(p.get("tag") or ("Ready-MVP Fit" if match.get("track_fit") in {"mvp_b2b_saas", "mvp_ready"} else "Top Priority")),
                "reason": str(p.get("reason") or match.get("why_it_fits") or ""),
            })

    if len(resolved) < 3:
        pool = sorted(
            [o for o in non_rolling if o.get("id") not in used_ids],
            key=lambda o: (
                -int(o.get("fit_score", 60)),
                0 if o.get("is_new_today") else 1,
                o.get("days_left") if o.get("days_left") is not None else 999,
            ),
        )
        for o in pool:
            if len(resolved) >= 3:
                break
            used_ids.add(o["id"])
            tag = (
                "Ready-MVP Fit 💼" if o.get("track_fit") in {"mvp_b2b_saas", "mvp_ready"}
                else ("New Today 🔥" if o.get("is_new_today") else "High Tech Match 🎯")
            )
            resolved.append({
                "rank": len(resolved) + 1,
                "opp": o,
                "tag": tag,
                "reason": str(o.get("why_it_fits") or o.get("benefits") or ""),
            })

    return resolved


def _render_card(opp: dict[str, Any], is_rolling: bool = False) -> str:
    oid = str(opp.get("id", ""))
    title = str(opp.get("title", ""))
    org = str(opp.get("org", ""))
    url = str(opp.get("url", ""))
    deadline = str(opp.get("deadline", "rolling"))
    days_left = opp.get("days_left")
    track = _norm_track(opp.get("track"))
    location = str(opp.get("location", "أونلاين عالمي"))
    elig_level = str(opp.get("eligibility_level", "✅ مؤهل بالكامل"))
    elig_notes = str(opp.get("eligibility_notes", ""))
    team_req = str(opp.get("team_requirement", "فردي أو فريق"))
    stage_req = str(opp.get("stage_requirement", "فكرة أو نموذج أولي"))
    benefits = str(opp.get("benefits", ""))
    why = str(opp.get("why_it_fits", ""))
    cal_url = opp.get("calendar_url")
    fit_score = int(opp.get("fit_score", 70))
    is_new = bool(opp.get("is_new_today"))
    is_urgent = bool(opp.get("is_urgent_lt_7d"))
    deadline_changed = bool(opp.get("deadline_changed"))
    prev_deadline = opp.get("previous_deadline")
    user_status = str(opp.get("user_status", "none"))
    user_notes = str(opp.get("user_notes", "") or "").strip()
    brief = opp.get("brief") if isinstance(opp.get("brief"), dict) else {}

    status_tokens = ["new" if is_new else "open"]
    if is_urgent:
        status_tokens.append("urgent")
    if is_rolling:
        status_tokens.append("rolling")

    elig_tok = _elig_token(elig_level)
    loc_tok = _loc_tokens(location)
    brief_text = " ".join(str(v) for v in brief.values() if v)
    search_blob = " ".join([
        title, org, location, benefits, why, elig_notes, brief_text, TRACK_SHORT.get(track, "")
    ]).lower()

    card_classes = ["opp-card"]
    if is_urgent:
        card_classes.append("card-urgent")
    if is_new:
        card_classes.append("card-new")

    badges_html: list[str] = []
    if is_new:
        badges_html.append('<span class="badge badge-new" data-en="New Today 🔥" data-ar="جديد اليوم 🔥">New Today 🔥</span>')
    else:
        badges_html.append('<span class="badge badge-open" data-en="Still Open" data-ar="ما زال مفتوحاً">Still Open</span>')
    if is_urgent:
        badges_html.append('<span class="badge badge-urgent" data-en="Closing &lt; 7d ⏰" data-ar="يقفل خلال أقل من 7 أيام ⏰">Closing &lt; 7d ⏰</span>')
    if deadline_changed and prev_deadline:
        badges_html.append(f'<span class="badge badge-changed" title="Previous deadline: {_esc(prev_deadline)}" data-en="Deadline Changed 📌" data-ar="تغيّر الموعد 📌">Deadline Changed 📌</span>')
    recurrence_txt = str(brief.get("recurrence_and_rarity") or "").strip()
    if recurrence_txt:
        rec_short = recurrence_txt.split("—")[0].split("(")[0].strip()[:34]
        rec_en, rec_ar = _translate_recurrence(rec_short)
        rec_cls = "badge-rare" if ("💎" in recurrence_txt or "نادر" in recurrence_txt or "مرة واحدة" in recurrence_txt) else "badge-open"
        badges_html.append(f'<span class="badge {rec_cls}" title="Recurrence &amp; scarcity" data-en="{_esc(rec_en)}" data-ar="{_esc(rec_ar)}">{_esc(rec_en)}</span>')

    flags = opp.get("eligibility_flags") if isinstance(opp.get("eligibility_flags"), dict) else {}
    if flags:
        if flags.get("undergrad") is True:
            badges_html.append('<span class="badge badge-open" title="Open to university students" data-en="🎓 Students" data-ar="🎓 طلاب">🎓 Students</span>')
        elif flags.get("undergrad") is False and flags.get("fresh_grad") is True:
            badges_html.append('<span class="badge badge-open" title="For graduates" data-en="🎓 Graduates" data-ar="🎓 خريجين">🎓 Graduates</span>')
        if flags.get("requires_company") is True:
            badges_html.append('<span class="badge badge-open" title="Requires registered legal entity" data-en="🏢 Company Req." data-ar="🏢 يتطلب شركة">🏢 Company Req.</span>')
        if flags.get("is_online") is True:
            badges_html.append('<span class="badge badge-open" title="Online participation" data-en="🌐 Online" data-ar="🌐 أونلاين">🌐 Online</span>')
        if flags.get("is_free") is True:
            badges_html.append('<span class="badge badge-open" title="Free to join" data-en="🆓 Free" data-ar="🆓 مجاني">🆓 Free</span>')
        govs = flags.get("governorate") or []
        if isinstance(govs, list) and govs:
            filtered_govs = [g for g in govs if not (flags.get("is_online") is True and str(g).lower() == "online")]
            if filtered_govs:
                govs_ar = ", ".join(str(g) for g in filtered_govs[:2])
                govs_en = ", ".join(GOV_EN_LABELS.get(str(g).lower(), str(g)) for g in filtered_govs[:2])
                badges_html.append(f'<span class="badge badge-open" title="Region" data-en="📍 {_esc(govs_en)}" data-ar="📍 {_esc(govs_ar)}">📍 {_esc(govs_en)}</span>')

    attr = opp.get("attribution")
    attr_line = ""
    if isinstance(attr, dict) and attr.get("label"):
        attr_line = f'<div class="card-org">📡 Scout: {_bidi_html(attr["label"])}</div>'
    elif isinstance(attr, str) and attr.strip():
        attr_line = f'<div class="card-org">📡 Scout: {_bidi_html(attr)}</div>'

    ev_code, ev_cls, ev_label = _infer_evidence_status(opp)
    risk_note = _build_risk_note(opp, ev_code)
    badges_html.append(f'<span class="badge {ev_cls}" title="Evidence verification status">{_esc(ev_label)}</span>')
    tr_en = TRACK_LABELS.get(track, TRACK_LABELS["1"])
    tr_ar = TRACK_LABELS_AR.get(track, TRACK_LABELS_AR["1"])
    badges_html.append(f'<span class="badge badge-track" data-en="{_esc(tr_en)}" data-ar="{_esc(tr_ar)}">{_esc(tr_en)}</span>')

    dl_text, dl_cls = _days_label(deadline, days_left)
    fp_cls = "elig-full" if elig_tok == "full" else "elig-cond"

    brief_rows: list[str] = []
    brief_labels = [
        ("organizer_profile", "🏛️ Organizer & Legitimacy:", "🏛️ مين المقدّم وتبع مين؟"),
        ("what_and_goal", "🎯 What & Goal:", "🎯 إيه الحدث وإيه هدفه؟"),
        ("agenda_and_flow", "🗺️ Format & Flow:", "🗺️ هيكون فيه إيه وهيمشي ازاي؟"),
        ("recurrence_and_rarity", "🔁 Recurrence & Scarcity:", "🔁 معدل التكرار والندرة:"),
        ("effort_and_deliverables", "⏱️ Effort & ROI:", "⏱️ مجهود التقديم والالتزام:"),
    ]
    for bkey, blabel_en, blabel_ar in brief_labels:
        bval = str(brief.get(bkey) or "").strip()
        if bval:
            brief_rows.append(
                f'<div class="brief-row"><span class="brief-k" data-en="{_esc(blabel_en)}" data-ar="{_esc(blabel_ar)}">{_esc(blabel_en)}</span> '
                f'<span class="brief-v">{_bidi_html(bval, block_if_long=(bkey != "recurrence_and_rarity"))}</span></div>'
            )

    brief_html = ""
    if brief_rows:
        brief_html = f"""
      <details class="brief-box">
        <summary data-en="📋 Deep Event Brief (5 Decisive Founder Questions)" data-ar="📋 الفهم السريع (Deep Event Brief — 5 أسئلة حاسمة)">📋 Deep Event Brief (5 Decisive Founder Questions)</summary>
        <div class="brief-body">
          {''.join(brief_rows)}
        </div>
      </details>"""

    cal_btn = ""
    if cal_url and not is_rolling:
        cal_btn = (
            f'<a class="btn btn-cal" href="{_esc(cal_url)}" target="_blank" '
            f'rel="noopener noreferrer" title="Add deadline to Google Calendar" data-en="📅 Calendar" data-ar="📅 أضف للتقويم">📅 Calendar</a>'
        )
    ics_btn = ""
    if not is_rolling and len(deadline) == 10 and deadline != "unverified":
        ics_btn = (
            f'<button type="button" class="btn btn-cal export-ics-btn" '
            f'data-title="{_esc(title)}" data-org="{_esc(org)}" data-date="{_esc(deadline)}" data-url="{_esc(url)}" '
            f'data-en="⬇ .ics" data-ar="⬇ .ics">⬇ .ics</button>'
        )

    sort_days = days_left if days_left is not None else 99999

    undergrad_flag = flags.get("undergrad")
    fresh_grad_flag = flags.get("fresh_grad")
    if undergrad_flag is True:
        undergrad_fp = "Yes ✅"
    elif undergrad_flag is False:
        undergrad_fp = "No (Grads) ❌" if fresh_grad_flag is True else "No ❌"
    else:
        undergrad_fp = "Unconfirmed ⚪"

    req_company_flag = flags.get("requires_company")
    if req_company_flag is True:
        company_fp = "Yes ⚠️"
    elif req_company_flag is False:
        company_fp = "No ❌"
    else:
        company_fp = "Unconfirmed ⚪"

    merged_dups = opp.get("merged_duplicate_titles") or []
    dup_line = (
        f'<div class="dup-merged">🔁 <strong data-en="Collapsed duplicate:" data-ar="تم دمج مكرر:">Collapsed duplicate:</strong> {", ".join(_bidi_html(x) for x in merged_dups)}</div>'
        if merged_dups else ""
    )

    elig_en = _translate_phrase_en(elig_level)
    team_en = _translate_phrase_en(team_req)
    stage_en = _translate_phrase_en(stage_req)
    loc_en = _translate_phrase_en(location)

    return f"""
    <article class="{' '.join(card_classes)}{' card-ev-blocked' if ev_code == 'UNVERIFIED_BLOCKED' else ''}"
      data-id="{_esc(oid)}"
      data-status="{' '.join(status_tokens)}"
      data-track="{_esc(track)}"
      data-elig="{_esc(elig_tok)}"
      data-evidence="{_esc(ev_code)}"
      data-loc="{_esc(loc_tok)}"
      data-fit="{fit_score}"
      data-days="{sort_days}"
      data-new="{'1' if is_new else '0'}"
      data-user-status="{_esc(user_status)}"
      data-search="{_esc(search_blob)}">
      <div class="card-top">
        <div class="card-badges">
          {''.join(badges_html)}
        </div>
        <div class="card-top-right">
          <span class="fit-pill {_fit_class(fit_score)}" data-base-fit="{fit_score}" title="Estimated profile match (human-overridable)">🎯 <span class="fit-num">{fit_score}</span>% <span class="override-badge" hidden>(Override)</span></span>
          <div class="deadline-pill {dl_cls}">{dl_text}</div>
        </div>
      </div>

      <h3 class="card-title">{_bidi_html(title)}</h3>
      <div class="card-org">🏛️ {_bidi_html(org)} &nbsp;·&nbsp; 📍 <bdi dir="auto" data-en="{_esc(loc_en)}" data-ar="{_esc(location)}">{_esc(loc_en)}</bdi></div>
      {attr_line}
      {dup_line}

      <div class="fineprint-box {fp_cls}">
        <div class="fp-header">
          <span class="fp-title" data-en="🔎 Fine Print Check" data-ar="🔎 فحص الشروط (Fine Print Check)">🔎 Fine Print Check</span>
          <span class="fp-level" data-en="{_esc(elig_en)}" data-ar="{_esc(elig_level)}">{_esc(elig_en)}</span>
        </div>
        <div class="fp-grid">
          <div class="fp-item"><span class="fp-k" data-en="Undergrad?" data-ar="طالب قبل التخرج؟">Undergrad?</span> <span class="fp-v"><bdi dir="auto">{undergrad_fp}</bdi></span></div>
          <div class="fp-item"><span class="fp-k" data-en="Team?" data-ar="فرد / فريق؟">Team?</span> <span class="fp-v"><bdi dir="auto" data-en="{_esc(team_en)}" data-ar="{_esc(team_req)}">{_esc(team_en)}</bdi></span></div>
          <div class="fp-item"><span class="fp-k" data-en="Stage?" data-ar="المرحلة المطلوبة؟">Stage?</span> <span class="fp-v"><bdi dir="auto" data-en="{_esc(stage_en)}" data-ar="{_esc(stage_req)}">{_esc(stage_en)}</bdi></span></div>
          <div class="fp-item"><span class="fp-k" data-en="Company Req?" data-ar="يشترط شركة مسجلة؟">Company Req?</span> <span class="fp-v"><bdi dir="auto">{company_fp}</bdi></span></div>
        </div>
        <p class="fp-notes">{_bidi_html(elig_notes)}</p>
      </div>

      <div class="risk-note">
        <strong data-en="⚠️ Why You Might Skip:" data-ar="⚠️ نقاط الحذر والمخاطر:">⚠️ Why You Might Skip:</strong> {_bidi_html(risk_note)}
      </div>

      <div class="card-details">
        <div class="detail-row">
          <span class="detail-label" data-en="🎁 Benefits &amp; Prizes:" data-ar="🎁 المزايا والجوائز:">🎁 Benefits &amp; Prizes:</span>
          <span class="detail-text">{_bidi_html(benefits, block_if_long=True)}</span>
        </div>
        <div class="detail-row">
          <span class="detail-label" data-en="🎯 Why It Fits:" data-ar="🎯 سبب الملاءمة لك:">🎯 Why It Fits:</span>
          <span class="detail-text">{_bidi_html(why, block_if_long=True)}</span>
        </div>
      </div>
      {brief_html}

      <div class="card-actions">
        <div class="card-actions-main">
          <a class="btn btn-primary" href="{_esc(url)}" target="_blank" rel="noopener noreferrer" data-en="Official Link ↗" data-ar="رابط التقديم الرسمي ↗">Official Link ↗</a>
          {cal_btn}
          {ics_btn}
        </div>
        <div class="tracker-group" role="group" aria-label="Opportunity decision gate">
          <button type="button" class="trk-btn" data-action="saved" data-en="⭐ Save" data-ar="⭐ حفظ">⭐ Save</button>
          <button type="button" class="trk-btn" data-action="applied" data-en="📝 Applied" data-ar="📝 قدمت">📝 Applied</button>
          <button type="button" class="trk-btn" data-action="dismissed" data-en="🙈 Dismiss" data-ar="🙈 إخفاء">🙈 Dismiss</button>
          <button type="button" class="trk-btn override-toggle-btn" data-en="✏️ Override Score" data-ar="✏️ تعديل التقييم">✏️ Override Score</button>
        </div>
        <input type="text" class="note-input" data-note-id="{_esc(oid)}" value="{_esc(user_notes)}" placeholder="📝 Quick founder note (auto-saved locally)..." />
        <div class="override-panel" hidden>
          <label><span data-en="Score (0–100):" data-ar="التقييم:">Score (0–100):</span> <input type="number" class="override-score-input" min="0" max="100" value="{fit_score}" /></label>
          <input type="text" class="override-reason-input" placeholder="Reason for overriding AI score..." />
          <button type="button" class="btn btn-cal override-apply-btn" data-en="Apply" data-ar="تطبيق">Apply</button>
          <button type="button" class="btn btn-cal override-reset-btn" data-en="Reset" data-ar="إعادة">Reset</button>
        </div>
      </div>
    </article>"""


def render_html_report(
    enriched: dict[str, Any],
    digest: dict[str, Any] | None = None,
    editorial: dict[str, Any] | None = None,
) -> str:
    digest = digest or {}
    editorial = editorial or {}

    run_meta = digest.get("run_meta", {})
    today_cairo = str(enriched.get("today_cairo") or run_meta.get("today_cairo") or "")
    generated_at = str(enriched.get("generated_at_cairo") or run_meta.get("timestamp_cairo") or today_cairo)
    opportunities: list[dict[str, Any]] = enriched.get("opportunities", [])
    summary = enriched.get("summary", {})

    # Split opportunities: rolling vs time-bound (general_or_idea vs mvp_b2b_saas)
    rolling_opps = [o for o in opportunities if o.get("days_left") is None]
    active_opps = [o for o in opportunities if o.get("days_left") is not None]

    idea_opps = [o for o in active_opps if o.get("track_fit") not in {"mvp_b2b_saas", "mvp_ready"}]
    mvp_opps = [o for o in active_opps if o.get("track_fit") in {"mvp_b2b_saas", "mvp_ready"}]

    urgent_opps = sorted(
        [o for o in active_opps if o.get("is_urgent_lt_7d")],
        key=lambda o: (o.get("days_left", 999), -int(o.get("fit_score", 0))),
    )

    raw_picks = editorial.get("top_picks") or enriched.get("top_picks") or []
    top_picks = _resolve_top_picks(opportunities, raw_picks)

    total_active = len(opportunities)
    new_today_cnt = sum(1 for o in opportunities if o.get("is_new_today"))
    urgent_cnt = len(urgent_opps)
    avg_fit = round(sum(int(o.get("fit_score", 70)) for o in opportunities) / len(opportunities)) if opportunities else 0

    # Build initial server-side user status & notes maps so JS merges history.json + live sync seamlessly
    initial_states = {
        str(o.get("id", "")): str(o.get("user_status", "none"))
        for o in opportunities
        if o.get("id") and o.get("user_status") in {"saved", "applied", "dismissed"}
    }
    initial_notes = {
        str(o.get("id", "")): str(o.get("user_notes", "")).strip()
        for o in opportunities
        if o.get("id") and str(o.get("user_notes", "")).strip()
    }

    # Urgent Banner HTML
    urgent_banner_html = ""
    if urgent_opps:
        u_rows: list[str] = []
        for u in urgent_opps:
            dleft = u.get("days_left", 0)
            d_txt_en = "Today!" if dleft == 0 else ("1 day left" if dleft == 1 else f"{dleft} days left")
            d_txt_ar = "متبقي اليوم!" if dleft == 0 else ("متبقي يوم واحد" if dleft == 1 else f"متبقي {dleft} أيام")
            new_chip = '<span class="mini-new" data-en="New Today 🔥" data-ar="جديد اليوم 🔥">New Today 🔥</span>' if u.get("is_new_today") else ""
            cal_link = (
                f'<a class="urgent-cal" href="{_esc(u.get("calendar_url"))}" target="_blank" rel="noopener noreferrer" title="Add to Calendar">📅</a>'
                if u.get("calendar_url") else ""
            )
            u_rows.append(f"""
          <div class="urgent-item" data-urgent-id="{_esc(u.get('id', ''))}">
            <div class="urgent-info">
              <span class="urgent-days" data-en="{_esc(d_txt_en)}" data-ar="{_esc(d_txt_ar)}">{_esc(d_txt_en)}</span>
              <span class="urgent-title">{_bidi_html(u.get('title'))}</span>
              <span class="urgent-meta">— {_bidi_html(u.get('org'))} · <bdi dir="ltr">{_esc(u.get('deadline'))}</bdi></span>
              {new_chip}
            </div>
            <div class="urgent-links">
              {cal_link}
              <a class="urgent-apply" href="{_esc(u.get('url'))}" target="_blank" rel="noopener noreferrer" data-en="Apply ↗" data-ar="التقديم ↗">Apply ↗</a>
            </div>
          </div>""")
        urgent_banner_html = f"""
    <section class="urgent-banner" id="urgentBanner">
      <div class="urgent-banner-head">
        <span data-en="⏰ Closing Soon — Opportunities Closing Within 7 Days ({len(urgent_opps)})" data-ar="⏰ تنبيه عاجل — فرص تقفل خلال 7 أيام أو أقل ({len(urgent_opps)})">⏰ Closing Soon — Opportunities Closing Within 7 Days ({len(urgent_opps)})</span>
      </div>
      <div class="urgent-list">
        {''.join(u_rows)}
      </div>
    </section>"""

    # Top 3 Picks HTML
    picks_cards_html: list[str] = []
    for pk in top_picks:
        o = pk["opp"]
        dl_str = o.get("deadline", "rolling")
        dl_left = o.get("days_left")
        left_part = f" · {dl_left}d left" if dl_left is not None else ""
        cal_a = (
            f'<a class="btn btn-cal" href="{_esc(o.get("calendar_url"))}" target="_blank" rel="noopener noreferrer" data-en="📅 Calendar" data-ar="📅 تقويم">📅 Calendar</a>'
            if o.get("calendar_url") else ""
        )
        picks_cards_html.append(f"""
        <article class="pick-card">
          <div>
            <div class="pick-header">
              <span class="pick-rank" data-en="#{pk['rank']} Top Pick" data-ar="#{pk['rank']} ترشيح اليوم">#{pk['rank']} Top Pick</span>
              <div style="display:flex;gap:6px;align-items:center;">
                <span class="fit-pill {_fit_class(int(o.get('fit_score', 80)))}">🎯 {int(o.get('fit_score', 80))}%</span>
                <span class="pick-tag">{_esc(pk['tag'])}</span>
              </div>
            </div>
            <h3 class="pick-title">{_bidi_html(o.get('title'))}</h3>
            <div class="pick-meta">🏛️ {_bidi_html(o.get('org'))} · ⏳ <bdi dir="ltr">{_esc(dl_str)}{_esc(left_part)}</bdi></div>
            <p class="pick-reason">{_bidi_html(pk['reason'])}</p>
          </div>
          <div class="pick-actions">
            <a class="btn btn-primary" href="{_esc(o.get('url'))}" target="_blank" rel="noopener noreferrer" data-en="Official Link ↗" data-ar="رابط التقديم الرسمي ↗">Official Link ↗</a>
            {cal_a}
          </div>
        </article>""")

    # Audit Footer & Source Health Diagnostics data
    feeds_ok = run_meta.get("feeds_ok", [])
    feeds_failed = run_meta.get("feeds_failed", [])
    feeds_skipped = run_meta.get("feeds_skipped", [])
    source_health = run_meta.get("source_health", [])
    rss_cand_cnt = len(digest.get("rss_unseen_candidates", []))
    link_alerts = digest.get("link_alerts", [])

    feed_pills: list[str] = []
    if source_health:
        for sh in source_health:
            sname = str(sh.get("name", "Source"))
            st = str(sh.get("status", "ok"))
            rcnt = int(sh.get("raw_count", 0))
            fcnt = int(sh.get("fresh_count", 0))
            if st == "ok":
                feed_pills.append(
                    f'<span class="feed-pill feed-ok" title="جديد غير مكرر: {fcnt} من {rcnt}">✓ {_esc(sname)} ({rcnt})</span>'
                )
            elif st == "ok_empty":
                feed_pills.append(
                    f'<span class="feed-pill feed-empty" title="المصدر متصل ولم ينشر جديداً حالياً">• {_esc(sname)} (0)</span>'
                )
            elif st == "optional_skipped":
                feed_pills.append(
                    f'<span class="feed-pill feed-opt" title="{_esc(sh.get("error", ""))}">○ {_esc(sname)}</span>'
                )
            else:
                feed_pills.append(
                    f'<span class="feed-pill feed-fail" title="{_esc(sh.get("error", ""))}">✗ {_esc(sname)}</span>'
                )
    else:
        feed_pills = [f'<span class="feed-pill feed-ok">✓ {_esc(name)}</span>' for name in feeds_ok]
        for ff in feeds_failed:
            feed_pills.append(
                f'<span class="feed-pill feed-fail">✗ {_esc(ff.get("name", "Feed"))} ({_esc(ff.get("error", "error"))})</span>'
            )
    if not feed_pills:
        feed_pills.append('<span class="feed-pill">لا توجد بيانات RSS لهذا التوليد</span>')

    rejected_today = editorial.get("rejected_today") or enriched.get("rejected_today") or []
    known_rejected = digest.get("known_rejected", [])
    near_miss_items = editorial.get("near_miss") or enriched.get("near_miss") or []
    sources_checked = editorial.get("sources_checked") or enriched.get("sources_checked") or []

    def _fmt_rej_title(r: dict[str, Any]) -> str:
        t = _esc(r.get("title") or r.get("url") or "")
        u = str(r.get("url") or "").strip()
        if u.startswith(("http://", "https://")):
            return f'<a href="{_esc(u)}" target="_blank" rel="noopener noreferrer" style="text-decoration:underline;"><strong>{t}</strong> ↗</a>'
        return f"<strong>{t}</strong>"

    rej_items_html: list[str] = []
    for r in rejected_today:
        recheck_badge = f" (إعادة فحص: {_esc(r['recheck_after'])})" if r.get("recheck_after") else ""
        rej_items_html.append(
            f'<li>{_fmt_rej_title(r)}'
            f'{(" (" + _esc(r.get("org")) + ")") if r.get("org") else ""}: '
            f'{_esc(r.get("reason"))}{recheck_badge}</li>'
        )
    if not rej_items_html and known_rejected:
        for r in known_rejected[:15]:
            rej_items_html.append(
                f'<li>{_fmt_rej_title(r)} (مرفوض سابقاً {_esc(r.get("rejected_on", ""))}): '
                f'{_esc(r.get("reason"))}</li>'
            )
    if not rej_items_html:
        rej_items_html.append("<li>لم تُسجّل فرص مستبعدة إضافية في هذا التشغيل.</li>")

    # Near-Miss cards HTML (open, valuable opportunities with extra blockers like registered company / grads / other niche)
    near_miss_cards_html: list[str] = []
    for nm in near_miss_items:
        nm_dl = str(nm.get("deadline", "rolling"))
        nm_dleft = nm.get("days_left")
        nm_dl_txt, nm_dl_cls = _days_label(nm_dl, nm_dleft)
        near_miss_cards_html.append(f"""
        <article class="nm-card">
          <div class="card-top">
            <span class="badge badge-changed">🔓 {_esc(nm.get('blocker_tag', 'شروط إضافية'))}</span>
            <div class="deadline-pill {nm_dl_cls}">{nm_dl_txt}</div>
          </div>
          <h3 class="card-title">{_esc(nm.get('title'))}</h3>
          <div class="card-org">🏛️ {_esc(nm.get('org', '—'))}{(' · 📍 ' + _esc(nm.get('location'))) if nm.get('location') else ''}</div>
          <p class="nm-note"><strong>لماذا لم تدخل القائمة الرئيسية؟</strong> {_esc(nm.get('why_not_direct', ''))}</p>
          {('<p class="nm-note"><strong>🎁 المزايا:</strong> ' + _esc(nm.get('benefits')) + '</p>') if nm.get('benefits') else ''}
          <div class="card-actions-main" style="margin-top:auto;">
            <a class="btn btn-cal" href="{_esc(nm.get('url'))}" target="_blank" rel="noopener noreferrer" style="width:100%;">فتح رابط الفرصة ↗</a>
          </div>
        </article>""")
    near_miss_body = (
        f'<div class="cards-grid">{"".join(near_miss_cards_html)}</div>'
        if near_miss_cards_html
        else '<p style="color:var(--muted);margin:0;">لا توجد فرص بشروط إضافية مسجلة في هذا التشغيل (تظهر هنا فرص الشركات المسجلة أو الخريجين أو المجالات التقنية الأخرى عند رصدها).</p>'
    )

    # Raw Discovery Inbox (No-Miss Mode: every unseen candidate from collectors not already in verified opportunities)
    verified_urls = {str(o.get("canonical_url") or o.get("url") or "").rstrip("/").lower() for o in opportunities}
    for o in opportunities:
        for mu in (o.get("merged_duplicate_urls") or []):
            if mu:
                verified_urls.add(str(mu).rstrip("/").lower())
    raw_cands = [
        c for c in digest.get("rss_unseen_candidates", [])
        if str(c.get("url") or "").rstrip("/").lower() not in verified_urls
    ]
    # Sort so real actionable Egypt events & open Devpost hackathons appear FIRST (not startup news!)
    raw_cands.sort(key=lambda c: (_raw_source_priority(str(c.get("source", ""))), str(c.get("source", ""))))

    v6_workers = (
        "egypt_events",
        "egypt_institutions",
        "internships",
        "hackathons",
        "incubators",
        "grants",
    )
    worker_ar = {
        "egypt_events": "🇪🇬 فعاليات مصر",
        "egypt_institutions": "🏛️ جامعات ومؤسسات مصر",
        "internships": "🎓 تدريبات وزمالات تقنية",
        "hackathons": "💻 هاكاثونات عالمية",
        "incubators": "🚀 حاضنات ومسرّعات",
        "grants": "🎁 منح ودعم وتمويل",
        "egypt": "🇪🇬 فعاليات مصر (v5)",
        "founders": "🚀 حاضنات ومنح (v5)",
        "other": "📌 أخرى",
    }
    raw_counts_by_w: dict[str, int] = {w: 0 for w in v6_workers}
    raw_rows_html: list[str] = []
    for c in raw_cands:
        w = str(c.get("worker") or "other").strip() or "other"
        raw_counts_by_w[w] = raw_counts_by_w.get(w, 0) + 1
        src = str(c.get("source", ""))
        src_label = SOURCE_AR_LABELS.get(src, src)
        ctitle = str(c.get("title", ""))
        curl = str(c.get("url", ""))
        csnip = str(c.get("snippet", ""))
        cdate = str(c.get("published_cairo", ""))[:10]
        rsearch = f"{ctitle} {src} {src_label} {csnip}".lower()
        t_dir = "rtl" if _is_mostly_arabic(ctitle) else "ltr"
        s_dir = "rtl" if _is_mostly_arabic(csnip) else "ltr"
        raw_rows_html.append(f"""
        <div class="raw-row" data-raw-worker="{_esc(w)}" data-raw-search="{_esc(rsearch)}">
          <div class="raw-meta">
            <span class="badge badge-track">{_esc(worker_ar.get(w, w))}</span>
            <span class="badge badge-open">{_esc(src_label)}</span>
            {('<bdi dir="ltr" class="raw-date">' + _esc(cdate) + '</bdi>') if cdate else ''}
          </div>
          <a class="raw-title dir-{t_dir}" dir="{t_dir}" href="{_esc(curl)}" target="_blank" rel="noopener noreferrer">{_esc(ctitle)} ↗</a>
          <div class="raw-snip dir-{s_dir}" dir="{s_dir}">{_esc(csnip[:200])}</div>
        </div>""")

    raw_worker_options_html: list[str] = [f'<option value="all">الكل ({len(raw_cands)})</option>']
    for w in v6_workers:
        raw_worker_options_html.append(
            f'<option value="{_esc(w)}">{_esc(worker_ar[w])} ({raw_counts_by_w.get(w, 0)})</option>'
        )
    for w, cnt in raw_counts_by_w.items():
        if w not in v6_workers and cnt > 0:
            raw_worker_options_html.append(
                f'<option value="{_esc(w)}">{_esc(worker_ar.get(w, w))} ({cnt})</option>'
            )

    sources_line = (
        "، ".join(_esc(s) for s in sources_checked)
        if sources_checked
        else "Devpost API، DoraHacks، Starfield Labs (Lablab)، Unstop، VC4A، Flat6Labs، ITIDA/TIEC، Creativa، INJAZ Egypt، GDG، Luma، Google Alerts."
    )

    link_alert_line = (
        f" · تنبيهات فحص الروابط التلقائي: {len(link_alerts)}"
        if link_alerts else " · جميع الروابط المفحوصة تلقائياً نشطة"
    )

    idea_cards_html = "\n".join(_render_card(o, is_rolling=False) for o in idea_opps)
    mvp_cards_html = "\n".join(_render_card(o, is_rolling=False) for o in mvp_opps)
    rolling_cards_html = "\n".join(_render_card(o, is_rolling=True) for o in rolling_opps)

    blocked_cnt = sum(1 for o in opportunities if _infer_evidence_status(o)[0] == "UNVERIFIED_BLOCKED")
    ready_cnt = len(opportunities) - blocked_cnt
    rej_cnt = len(rejected_today) if rejected_today else len(known_rejected)
    raw_inbox_cnt = len(raw_cands)
    substantive_cnt = len(opportunities) + len(near_miss_items)
    noise_triage_cnt = rej_cnt + raw_inbox_cnt
    total_scanned = substantive_cnt + noise_triage_cnt
    manual_before_min = round((substantive_cnt * 4.0) + (noise_triage_cnt * 0.5), 1)
    assisted_after_min = round((ready_cnt * 1.0) + (blocked_cnt * 2.5), 1)
    net_saved_min = round(max(0.0, manual_before_min - assisted_after_min), 1)
    net_saved_hrs = round(net_saved_min / 60.0, 1)
    saved_pct_int = round((net_saved_min / manual_before_min) * 100.0) if manual_before_min > 0 else 0

    return f"""<!DOCTYPE html>
<html lang="en" dir="ltr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Opportunity Radar v6.1 — Founder Intelligence | {_esc(today_cairo)}</title>
  <style>
    :root {{
      --bg: #f6f8fc;
      --surface: #ffffff;
      --surface-soft: #f1f5f9;
      --text: #0f172a;
      --muted: #475569;
      --border: #e2e8f0;
      --primary: #1d4ed8;
      --primary-hover: #1e40af;
      --accent: #0ea5e9;
      --urgent-bg: #fef2f2;
      --urgent-border: #fca5a5;
      --urgent-text: #b91c1c;
      --new-bg: #fff7ed;
      --new-border: #fdba74;
      --new-text: #c2410c;
      --ok-bg: #f0fdf4;
      --ok-border: #86efac;
      --ok-text: #15803d;
      --warn-bg: #fffbeb;
      --warn-border: #fde68a;
      --warn-text: #b45309;
      --card-grad-end: #f8fafc;
      --radius: 14px;
      --shadow: 0 2px 10px rgba(15, 23, 42, 0.05);
    }}
    body.dark {{
      --bg: #0b1120;
      --surface: #131c31;
      --surface-soft: #1b2640;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --border: #263554;
      --primary: #38bdf8;
      --primary-hover: #0ea5e9;
      --urgent-bg: #2c1215;
      --urgent-border: #991b1b;
      --urgent-text: #fca5a5;
      --new-bg: #2d1b0e;
      --new-border: #c2410c;
      --new-text: #fdba74;
      --ok-bg: #0d2818;
      --ok-border: #166534;
      --ok-text: #86efac;
      --warn-bg: #29200a;
      --warn-border: #a16207;
      --warn-text: #fcd34d;
      --card-grad-end: #162038;
      --shadow: 0 4px 16px rgba(0, 0, 0, 0.28);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Cairo", "Tajawal", "Noto Sans Arabic", "Segoe UI", Tahoma, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.65;
      transition: background 0.2s, color 0.2s;
    }}
    a {{ color: inherit; }}
    .hidden {{ display: none !important; }}
    .container {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 24px 18px 64px;
    }}

    /* Header */
    .hero {{
      background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 60%, #0369a1 100%);
      color: #fff;
      border-radius: 20px;
      padding: 26px 26px 22px;
      box-shadow: 0 10px 28px rgba(15, 23, 42, 0.18);
      margin-bottom: 22px;
    }}
    .hero-top {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      flex-wrap: wrap;
      gap: 14px;
    }}
    .hero h1 {{ margin: 0 0 6px; font-size: 1.7rem; }}
    .hero-sub {{ margin: 0; color: #cbd5e1; font-size: 0.94rem; }}
    .hero-tools {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .hero-time {{
      background: rgba(255, 255, 255, 0.14);
      border: 1px solid rgba(255, 255, 255, 0.22);
      padding: 7px 13px;
      border-radius: 999px;
      font-size: 0.85rem;
      white-space: nowrap;
    }}
    .hero-btn {{
      background: rgba(255, 255, 255, 0.16);
      color: #fff;
      border: 1px solid rgba(255, 255, 255, 0.28);
      padding: 7px 12px;
      border-radius: 999px;
      font-family: inherit;
      font-size: 0.84rem;
      font-weight: 700;
      cursor: pointer;
    }}
    .hero-btn:hover {{ background: rgba(255, 255, 255, 0.28); }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px;
      margin-top: 18px;
    }}
    .kpi-card {{
      background: rgba(255, 255, 255, 0.11);
      border: 1px solid rgba(255, 255, 255, 0.18);
      border-radius: 14px;
      padding: 13px 15px;
    }}
    .kpi-num {{ font-size: 1.75rem; font-weight: 800; line-height: 1.15; }}
    .kpi-label {{ font-size: 0.83rem; color: #e2e8f0; margin-top: 4px; }}

    /* Urgent Banner */
    .urgent-banner {{
      background: var(--urgent-bg);
      border: 1.5px solid var(--urgent-border);
      border-radius: var(--radius);
      padding: 16px 20px;
      margin-bottom: 24px;
    }}
    .urgent-banner-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
      color: var(--urgent-text);
      font-weight: 800;
      font-size: 1.03rem;
    }}
    .urgent-list {{ display: flex; flex-direction: column; gap: 8px; }}
    .urgent-item {{
      background: var(--surface);
      border: 1px solid var(--urgent-border);
      border-radius: 10px;
      padding: 10px 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }}
    .urgent-item.is-done {{ opacity: 0.55; }}
    .urgent-info {{
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px 8px;
      flex: 1 1 auto;
      min-width: 0;
    }}
    .urgent-days {{
      background: #dc2626;
      color: #fff;
      font-size: 0.78rem;
      font-weight: 700;
      padding: 3px 9px;
      border-radius: 999px;
      flex-shrink: 0;
      white-space: nowrap;
    }}
    .urgent-title {{ font-weight: 700; font-size: 0.95rem; overflow-wrap: anywhere; }}
    .urgent-meta {{ color: var(--muted); font-size: 0.84rem; }}
    .mini-new {{
      background: var(--new-bg);
      color: var(--new-text);
      border: 1px solid var(--new-border);
      font-size: 0.75rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
      white-space: nowrap;
    }}
    .urgent-links {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
      white-space: nowrap;
    }}
    .urgent-apply {{
      background: #dc2626;
      color: #fff;
      text-decoration: none;
      font-size: 0.83rem;
      font-weight: 700;
      padding: 6px 12px;
      border-radius: 8px;
      white-space: nowrap;
    }}
    .urgent-apply:hover {{ background: #b91c1c; }}
    .urgent-cal {{
      text-decoration: none;
      background: var(--surface-soft);
      border: 1px solid var(--border);
      padding: 5px 9px;
      border-radius: 8px;
      font-size: 0.9rem;
      white-space: nowrap;
    }}
    @media (max-width: 560px) {{
      .urgent-item {{ flex-wrap: wrap; }}
      .urgent-links {{ margin-inline-start: auto; }}
    }}

    /* Sections & Top Picks */
    .section-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
      margin: 26px 0 14px;
    }}
    .section-head h2 {{ margin: 0; font-size: 1.28rem; }}
    .count-pill {{
      background: var(--surface-soft);
      color: var(--primary);
      border: 1px solid var(--border);
      font-weight: 700;
      font-size: 0.83rem;
      padding: 4px 12px;
      border-radius: 999px;
    }}
    .picks-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(310px, 1fr));
      gap: 16px;
      margin-bottom: 24px;
    }}
    .pick-card {{
      background: linear-gradient(180deg, var(--surface) 0%, var(--card-grad-end) 100%);
      border: 1.5px solid var(--accent);
      border-radius: var(--radius);
      padding: 18px;
      box-shadow: var(--shadow);
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .pick-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }}
    .pick-rank {{ font-size: 0.8rem; font-weight: 800; color: var(--primary); }}
    .pick-tag {{
      background: var(--surface-soft);
      color: var(--primary);
      border: 1px solid var(--border);
      font-size: 0.75rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
    }}
    .pick-title {{ margin: 0 0 4px; font-size: 1.05rem; }}
    .pick-meta {{ font-size: 0.83rem; color: var(--muted); margin-bottom: 10px; }}
    .pick-reason {{ font-size: 0.9rem; margin: 0 0 14px; }}
    .pick-actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}

    /* Filter Bar */
    .filter-panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 15px 17px;
      box-shadow: var(--shadow);
      position: sticky;
      top: 10px;
      z-index: 20;
      margin-bottom: 22px;
    }}
    .filter-grid {{
      display: grid;
      grid-template-columns: 1.8fr repeat(6, 1fr) auto;
      gap: 9px;
      align-items: center;
    }}
    @media (max-width: 1080px) {{
      .filter-grid {{ grid-template-columns: repeat(3, 1fr); }}
      .filter-panel {{ position: static; }}
    }}
    @media (max-width: 640px) {{
      .filter-grid {{ grid-template-columns: 1fr; }}
    }}
    .filter-input, .filter-select {{
      width: 100%;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 10px;
      font-family: inherit;
      font-size: 0.85rem;
      background: var(--surface-soft);
      color: var(--text);
    }}
    .filter-reset {{
      padding: 8px 13px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--surface-soft);
      cursor: pointer;
      font-family: inherit;
      font-weight: 700;
      font-size: 0.84rem;
      color: var(--muted);
    }}
    .filter-reset:hover {{ border-color: var(--primary); color: var(--text); }}
    .filter-status-bar {{
      margin-top: 10px;
      font-size: 0.84rem;
      color: var(--muted);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }}

    /* Cards */
    .cards-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
      gap: 16px;
    }}
    .cards-grid.cols-2 {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
    @media (max-width: 520px) {{
      .cards-grid, .cards-grid.cols-2 {{ grid-template-columns: 1fr; }}
    }}
    body.showcase-mode .container {{
      max-width: 1200px;
      padding: 18px;
    }}
    body.showcase-mode .hero,
    body.showcase-mode .filter-panel,
    body.showcase-mode #urgentBanner,
    body.showcase-mode #topPicksSection,
    body.showcase-mode .section-head,
    body.showcase-mode details.rolling-box,
    body.showcase-mode .audit-footer {{
      display: none !important;
    }}
    .opp-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px;
      box-shadow: var(--shadow);
      display: flex;
      flex-direction: column;
      gap: 11px;
      transition: transform 0.15s, border-color 0.15s, opacity 0.15s;
    }}
    .opp-card:hover {{ border-color: var(--accent); }}
    .opp-card.card-urgent {{ border-top: 3px solid #dc2626; }}
    .opp-card.card-new {{ border-right: 4px solid #f97316; }}
    .opp-card[data-user-status="applied"] {{ border-color: #22c55e; }}
    .opp-card[data-user-status="saved"] {{ border-color: #eab308; }}
    .opp-card[data-user-status="dismissed"] {{ opacity: 0.55; }}

    .card-top {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .card-top-right {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}
    .card-badges {{ display: flex; flex-wrap: wrap; gap: 6px; }}
    .badge {{
      font-size: 0.74rem;
      font-weight: 700;
      padding: 3px 9px;
      border-radius: 999px;
      border: 1px solid transparent;
    }}
    .badge-new {{ background: var(--new-bg); color: var(--new-text); border-color: var(--new-border); }}
    .badge-open {{ background: var(--surface-soft); color: var(--muted); border-color: var(--border); }}
    .badge-urgent {{ background: var(--urgent-bg); color: var(--urgent-text); border-color: var(--urgent-border); }}
    .badge-changed {{ background: var(--warn-bg); color: var(--warn-text); border-color: var(--warn-border); }}
    .badge-rare {{ background: #f3e8ff; color: #7e22ce; border-color: #d8b4fe; }}
    body.dark .badge-rare {{ background: #2e1065; color: #d8b4fe; border-color: #7e22ce; }}
    .badge-track {{ background: var(--surface-soft); color: var(--primary); border-color: var(--border); }}

    .fit-pill {{
      font-size: 0.76rem;
      font-weight: 800;
      padding: 3px 9px;
      border-radius: 999px;
      border: 1px solid transparent;
    }}
    .fit-high {{ background: var(--ok-bg); color: var(--ok-text); border-color: var(--ok-border); }}
    .fit-med {{ background: var(--surface-soft); color: var(--primary); border-color: var(--border); }}
    .fit-low {{ background: var(--surface-soft); color: var(--muted); border-color: var(--border); }}

    .deadline-pill {{
      font-size: 0.78rem;
      background: var(--surface-soft);
      border: 1px solid var(--border);
      padding: 3px 10px;
      border-radius: 999px;
      white-space: nowrap;
    }}
    .deadline-urgent {{
      background: var(--urgent-bg);
      color: var(--urgent-text);
      border-color: var(--urgent-border);
    }}
    .card-title {{ margin: 0; font-size: 1.07rem; line-height: 1.4; }}
    .card-org {{ font-size: 0.84rem; color: var(--muted); }}

    /* Fine Print Box */
    .fineprint-box {{
      border-radius: 10px;
      padding: 11px 12px;
      font-size: 0.84rem;
      border: 1px solid var(--border);
    }}
    .fineprint-box.elig-full {{ background: var(--ok-bg); border-color: var(--ok-border); }}
    .fineprint-box.elig-cond {{ background: var(--warn-bg); border-color: var(--warn-border); }}
    .fp-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 8px;
      font-weight: 800;
      font-size: 0.82rem;
    }}
    .elig-full .fp-level {{ color: var(--ok-text); }}
    .elig-cond .fp-level {{ color: var(--warn-text); }}
    .fp-grid {{
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 6px 10px;
      margin-bottom: 7px;
    }}
    .fp-item {{ font-size: 0.8rem; unicode-bidi: isolate; }}
    .fp-k {{ color: var(--muted); margin-inline-end: 4px; unicode-bidi: isolate; }}
    .fp-v {{ font-weight: 700; unicode-bidi: isolate; }}
    .fp-notes {{ margin: 0; font-size: 0.82rem; color: var(--text); opacity: 0.9; unicode-bidi: isolate; }}

    .card-details {{ display: flex; flex-direction: column; gap: 7px; font-size: 0.86rem; flex-grow: 1; }}
    .detail-row, .brief-row {{ unicode-bidi: isolate; }}
    .detail-label {{ font-weight: 800; margin-inline-end: 4px; unicode-bidi: isolate; }}
    .detail-text {{ unicode-bidi: isolate; }}
    .bidi-rtl {{ unicode-bidi: isolate; direction: rtl; }}
    .bidi-block-rtl {{ display: block; margin-top: 2px; unicode-bidi: isolate; direction: rtl; text-align: right; }}
    .bidi-ltr {{ unicode-bidi: isolate; direction: ltr; }}
    html[dir="ltr"] .opp-card,
    html[dir="ltr"] .fineprint-box,
    html[dir="ltr"] .fp-grid,
    html[dir="ltr"] .fp-item,
    html[dir="ltr"] .detail-row,
    html[dir="ltr"] .brief-row,
    html[dir="ltr"] .risk-note {{ direction: ltr; text-align: left; }}
    html[dir="rtl"] .opp-card,
    html[dir="rtl"] .fineprint-box,
    html[dir="rtl"] .fp-grid,
    html[dir="rtl"] .fp-item,
    html[dir="rtl"] .detail-row,
    html[dir="rtl"] .brief-row,
    html[dir="rtl"] .risk-note {{ direction: rtl; text-align: right; }}

    /* Deep Event Brief (Zero-Click Context v5.0) */
    details.brief-box {{
      background: var(--surface-soft);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 8px 11px;
      font-size: 0.82rem;
    }}
    details.brief-box summary {{
      cursor: pointer;
      font-weight: 800;
      color: var(--primary);
      list-style: none;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    details.brief-box summary::after {{
      content: "▾";
      font-size: 0.9rem;
      opacity: 0.75;
    }}
    details.brief-box[open] summary::after {{
      content: "▴";
    }}
    .brief-body {{
      margin-top: 8px;
      padding-top: 8px;
      border-top: 1px dashed var(--border);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .brief-row {{ line-height: 1.5; }}
    .brief-k {{ font-weight: 800; color: var(--text); }}
    .brief-v {{ color: var(--muted); }}

    .note-input {{
      width: 100%;
      padding: 6px 10px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--surface-soft);
      color: var(--text);
      font-family: inherit;
      font-size: 0.8rem;
    }}
    .note-input:focus {{ outline: none; border-color: var(--accent); }}
    .risk-note {{
      background: var(--warn-bg);
      border: 1px solid var(--warn-border);
      color: var(--warn-text);
      border-radius: 8px;
      padding: 7px 10px;
      font-size: 0.8rem;
      line-height: 1.45;
    }}
    .dup-merged {{
      background: #eff6ff;
      border: 1px solid #bfdbfe;
      color: #1e40af;
      border-radius: 8px;
      padding: 5px 9px;
      font-size: 0.78rem;
      font-weight: 700;
    }}
    .badge-ev-ok {{ background: var(--ok-bg); color: var(--ok-text); border: 1px solid var(--ok-border); }}
    .badge-ev-cond {{ background: var(--warn-bg); color: var(--warn-text); border: 1px solid var(--warn-border); }}
    .badge-ev-blocked {{ background: var(--urgent-bg); color: var(--urgent-text); border: 1px solid var(--urgent-border); }}
    .card-ev-blocked {{ border-inline-start: 4px solid #dc2626; }}
    .override-panel {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
      background: var(--surface-soft);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 7px 9px;
      font-size: 0.8rem;
      width: 100%;
    }}
    .override-panel[hidden] {{ display: none; }}
    .override-score-input {{ width: 66px; padding: 4px 6px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); color: var(--text); }}
    .override-reason-input {{ flex: 1; min-width: 160px; padding: 4px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); color: var(--text); }}
    .bv-strip {{
      margin-top: 12px;
      background: rgba(255, 255, 255, 0.14);
      border: 1px solid rgba(255, 255, 255, 0.24);
      border-radius: 10px;
      padding: 10px 14px;
      font-size: 0.82rem;
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      align-items: center;
      justify-content: space-between;
    }}
    .sync-pill {{
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 700;
      border: 1px solid rgba(255,255,255,0.26);
      background: rgba(255,255,255,0.12);
      white-space: nowrap;
    }}
    .sync-pill.sync-live {{ background: rgba(34, 197, 94, 0.22); border-color: rgba(134, 239, 172, 0.55); color: #dcfce7; }}
    .feed-empty {{ background: var(--surface-soft); color: var(--muted); border-color: var(--border); }}
    .feed-opt {{ background: var(--warn-bg); color: var(--warn-text); border-color: var(--warn-border); opacity: 0.85; }}

    /* Actions & Tracker Buttons */
    .card-actions {{
      display: flex;
      flex-direction: column;
      gap: 9px;
      margin-top: 4px;
      padding-top: 10px;
      border-top: 1px dashed var(--border);
    }}
    .card-actions-main {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 5px;
      text-decoration: none;
      padding: 8px 13px;
      border-radius: 10px;
      font-size: 0.84rem;
      font-weight: 700;
      cursor: pointer;
      border: 1px solid transparent;
    }}
    .btn-primary {{ background: #1d4ed8; color: #fff; flex: 1; min-width: 140px; }}
    .btn-primary:hover {{ background: #1e40af; }}
    .btn-cal {{ background: var(--surface-soft); color: var(--text); border-color: var(--border); }}
    .btn-cal:hover {{ border-color: var(--primary); }}

    .tracker-group {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 6px;
    }}
    .trk-btn {{
      background: var(--surface-soft);
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 5px 6px;
      font-family: inherit;
      font-size: 0.78rem;
      font-weight: 700;
      cursor: pointer;
    }}
    .trk-btn:hover {{ color: var(--text); border-color: var(--accent); }}
    .trk-btn.active-saved {{ background: #fef9c3; color: #854d0e; border-color: #eab308; }}
    .trk-btn.active-applied {{ background: #dcfce7; color: #166534; border-color: #22c55e; }}
    .trk-btn.active-dismissed {{ background: #fee2e2; color: #991b1b; border-color: #ef4444; }}

    .empty-state {{
      display: none;
      text-align: center;
      padding: 28px;
      background: var(--surface);
      border: 1px dashed var(--border);
      border-radius: var(--radius);
      color: var(--muted);
      font-weight: 600;
    }}

    /* Rolling Details */
    details.rolling-box {{
      margin-top: 30px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 14px 18px;
      box-shadow: var(--shadow);
    }}
    details.rolling-box summary {{
      cursor: pointer;
      font-weight: 800;
      font-size: 1.08rem;
      list-style: none;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .rolling-inner {{ margin-top: 16px; }}
    .nm-card {{
      background: var(--surface-soft);
      border: 1px dashed var(--warn-border);
      border-radius: var(--radius);
      padding: 15px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .nm-note {{ margin: 0; font-size: 0.84rem; color: var(--muted); }}
    .raw-controls {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }}
    .raw-list {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
      gap: 10px;
      max-height: 520px;
      overflow-y: auto;
      padding-left: 4px;
    }}
    .raw-row {{
      background: var(--surface-soft);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      display: flex;
      flex-direction: column;
      gap: 5px;
    }}
    .raw-meta {{ display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }}
    .raw-date {{ font-size: 0.74rem; color: var(--muted); }}
    .raw-title {{ font-weight: 700; font-size: 0.9rem; color: var(--primary); text-decoration: none; display: block; }}
    .raw-title:hover {{ text-decoration: underline; }}
    .raw-snip {{ font-size: 0.79rem; color: var(--muted); line-height: 1.48; }}
    .dir-ltr {{ direction: ltr; text-align: left; unicode-bidi: isolate; }}
    .dir-rtl {{ direction: rtl; text-align: right; unicode-bidi: isolate; }}

    /* Audit Footer */
    .audit-footer {{
      margin-top: 34px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 20px 22px;
      font-size: 0.86rem;
      color: var(--muted);
    }}
    .audit-footer h3 {{ margin: 0 0 12px; color: var(--text); font-size: 1.05rem; }}
    .audit-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 18px;
    }}
    .feed-pills {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }}
    .feed-pill {{
      font-size: 0.76rem;
      padding: 3px 9px;
      border-radius: 999px;
      font-weight: 700;
      border: 1px solid var(--border);
    }}
    .feed-ok {{ background: var(--ok-bg); color: var(--ok-text); border-color: var(--ok-border); }}
    .feed-fail {{ background: var(--urgent-bg); color: var(--urgent-text); border-color: var(--urgent-border); }}
    .audit-list {{ margin: 8px 0 0; padding-right: 18px; }}
    .audit-list li {{ margin-bottom: 6px; }}
  </style>
</head>
<body>
  <div class="container">
    <!-- Hero Header -->
    <header class="hero">
      <div class="hero-top">
        <div>
          <h1 data-en="🎯 Opportunity Radar — Tech &amp; Founder Intelligence (v6.1)" data-ar="🎯 رادار الفرص الريادية والتقنية (v6.1)">🎯 Opportunity Radar — Tech &amp; Founder Intelligence (v6.1)</h1>
          <p class="hero-sub" data-en="122-Source Hybrid Engine · Tech (AI Agents · Full-Stack · Cloud · FinTech) + Founder Programs (Hackathons · Incubators · Grants · Pitch)" data-ar="محرك هجين من 122 مصدراً · تكنولوجيا (AI Agents · Full-Stack · Cloud · FinTech) + برامج مؤسسين (هاكاثونات · حاضنات · منح · Pitch)">122-Source Hybrid Engine · Tech (AI Agents · Full-Stack · Cloud · FinTech) + Founder Programs (Hackathons · Incubators · Grants · Pitch)</p>
        </div>
        <div class="hero-tools">
          <span class="sync-pill" id="syncBadge" title="Local sync server status">⚪ Local Browser Mode</span>
          <span class="hero-time">🕒 <bdi dir="ltr">{_esc(_format_cairo_time(generated_at))}</bdi></span>
          <button type="button" class="hero-btn" id="langToggle">🌐 EN / AR</button>
          <button type="button" class="hero-btn" id="themeToggle" data-en="🌙 Dark Mode" data-ar="🌙 الوضع الداكن">🌙 Dark Mode</button>
          <button type="button" class="hero-btn" id="exportStateBtn" title="Export saved/applied/dismissed, quick notes, and AI score overrides as decisions.json" data-en="💾 Export decisions.json" data-ar="💾 تصدير decisions.json">💾 Export decisions.json</button>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-num">{total_active}</div>
          <div class="kpi-lbl-wrap kpi-label" data-en="Actionable Cards ({ready_cnt} ready/cond. + {blocked_cnt} blocked · {len(active_opps)} dated + {len(rolling_opps)} rolling)" data-ar="إجمالي الفرص المناسبة ({len(active_opps)} مؤقتة + {len(rolling_opps)} دائمة · {blocked_cnt} محجوبة)">Actionable Cards ({ready_cnt} ready/cond. + {blocked_cnt} blocked · {len(active_opps)} dated + {len(rolling_opps)} rolling)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-num">{new_today_cnt} 🔥</div>
          <div class="kpi-label" data-en="New Today" data-ar="فرص جديدة اليوم">New Today</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-num">{urgent_cnt} ⏰</div>
          <div class="kpi-label" data-en="Closing ≤ 7 Days" data-ar="تقفل خلال 7 أيام أو أقل">Closing ≤ 7 Days</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-num" id="kpiTracked">0 📝 · 0 ⭐</div>
          <div class="kpi-label" data-en="Your Tracker (Applied · Saved)" data-ar="متابعتك (قدّمت · محفوظ)">Your Tracker (Applied · Saved)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-num">~{net_saved_hrs:.1f}h ({saved_pct_int}%)</div>
          <div class="kpi-lbl-wrap kpi-label" data-en="Est. Triage Time Saved (Assumed · Full Sweep)" data-ar="الوقت التقديري الموفّر (افتراضي · مسح شامل)">Est. Triage Time Saved (Assumed · Full Sweep)</div>
        </div>
      </div>

      <div class="bv-strip">
        <span><strong>Full Accumulated Sweep:</strong> {total_scanned} items ({len(opportunities)} open [{ready_cnt} ready/cond. + {blocked_cnt} UNVERIFIED_BLOCKED] · {len(near_miss_items)} near-miss · {rej_cnt} rejected · {raw_inbox_cnt} raw inbox)</span>
        <span><strong>Tiered Time-Saved (Assumed):</strong> {substantive_cnt}×4m + {noise_triage_cnt}×0.5m = {manual_before_min:g}m → {ready_cnt}×1m + {blocked_cnt}×2.5m = {assisted_after_min:g}m ⇒ <strong>~{net_saved_hrs:.1f}h ({saved_pct_int}%) saved</strong></span>
      </div>
    </header>

    {urgent_banner_html}

    <!-- Top 3 Picks -->
    <section id="topPicksSection">
      <div class="section-head">
        <h2 data-en="⭐ Top 3 Picks Today" data-ar="⭐ أفضل 3 ترشيحات لك اليوم (Top 3 Picks)">⭐ Top 3 Picks Today</h2>
        <span class="count-pill" data-en="Ranked by AI Agents · SaaS · Founder Fit" data-ar="مختارة بناءً على AI Agents · SaaS · ملاءمة المؤسس">Ranked by AI Agents · SaaS · Founder Fit</span>
      </div>
      <div class="picks-grid">
        {''.join(picks_cards_html)}
      </div>
    </section>

    <!-- Sticky Filters & Sort -->
    <section class="filter-panel">
      <div class="filter-grid">
        <input id="searchInput" class="filter-input" type="search" placeholder="🔍 Search title, org, AI Agents, prizes..." />
        <select id="statusFilter" class="filter-select" aria-label="Filter by status">
          <option value="all" data-en="Status: All" data-ar="الحالة: الكل">Status: All</option>
          <option value="new" data-en="New Today 🔥" data-ar="جديد اليوم 🔥">New Today 🔥</option>
          <option value="urgent" data-en="Closing ≤ 7d ⏰" data-ar="يقفل ≤ 7 أيام ⏰">Closing ≤ 7d ⏰</option>
          <option value="open" data-en="Still Open" data-ar="ما زال مفتوحاً">Still Open</option>
        </select>
        <select id="trackFilter" class="filter-select" aria-label="Filter by track">
          <option value="all" data-en="Track: All" data-ar="المسار: الكل">Track: All</option>
          <option value="1">1) Hackathons &amp; AI</option>
          <option value="2">2) Incubators &amp; Pre-Seed</option>
          <option value="3">3) Fellowships &amp; Founders</option>
          <option value="4">4) Grants &amp; Cloud Credits</option>
          <option value="5">5) Summits &amp; Pitch</option>
        </select>
        <select id="eligFilter" class="filter-select" aria-label="Filter by eligibility">
          <option value="all" data-en="Eligibility: All" data-ar="الأهلية: الكل">Eligibility: All</option>
          <option value="full" data-en="✅ Fully Eligible" data-ar="✅ مؤهل بالكامل">✅ Fully Eligible</option>
          <option value="conditional" data-en="⚠️ Conditional" data-ar="⚠️ مؤهل بشروط">⚠️ Conditional</option>
        </select>
        <select id="evFilter" class="filter-select" aria-label="Filter by evidence status">
          <option value="all" data-en="Evidence: All" data-ar="التحقق: الكل">Evidence: All</option>
          <option value="Verified">Verified</option>
          <option value="Conditional">Conditional</option>
          <option value="UNVERIFIED_BLOCKED">Blocked (Manual Check)</option>
        </select>
        <select id="locFilter" class="filter-select" aria-label="Filter by location">
          <option value="all" data-en="Location: All" data-ar="المكان: الكل">Location: All</option>
          <option value="egypt" data-en="📍 In-Person / Regional" data-ar="🇪🇬 مصر / حضوري">📍 In-Person / Regional</option>
          <option value="online" data-en="🌍 Online / Global" data-ar="🌍 أونلاين / عالمي">🌍 Online / Global</option>
        </select>
        <select id="myFilter" class="filter-select" aria-label="Filter by user status">
          <option value="active" data-en="Tracker: Active (Hide Dismissed)" data-ar="متابعتي: النشط (بدون المخفي)">Tracker: Active (Hide Dismissed)</option>
          <option value="all" data-en="All (Including Dismissed)" data-ar="الكل (شاملاً المخفي)">All (Including Dismissed)</option>
          <option value="saved" data-en="⭐ Saved Only" data-ar="⭐ المحفوظة فقط">⭐ Saved Only</option>
          <option value="applied" data-en="📝 Applied Only" data-ar="📝 التي قدمت عليها">📝 Applied Only</option>
          <option value="dismissed" data-en="🙈 Dismissed Only" data-ar="🙈 المخفية فقط">🙈 Dismissed Only</option>
        </select>
        <select id="sortSelect" class="filter-select" aria-label="Sort order">
          <option value="deadline" data-en="Sort: ⏳ Closest Deadline" data-ar="ترتيب: ⏳ الأقرب إغلاقاً">Sort: ⏳ Closest Deadline</option>
          <option value="fit" data-en="Sort: 🎯 Highest Fit" data-ar="ترتيب: 🎯 الأعلى ملاءمة">Sort: 🎯 Highest Fit</option>
          <option value="new" data-en="Sort: 🔥 Newest First" data-ar="ترتيب: 🔥 الجديد أولاً">Sort: 🔥 Newest First</option>
        </select>
        <button id="resetBtn" class="filter-reset" type="button" data-en="Reset" data-ar="إعادة ضبط">Reset</button>
      </div>
      <div class="filter-status-bar">
        <span id="visibleCounter">Showing {len(active_opps)} dated opportunities (+ {len(rolling_opps)} rolling resources)</span>
        <span id="syncHint">Click ⭐ / 📝 / 🙈, edit score overrides, or export decisions.json (saved locally in browser)</span>
      </div>
    </section>

    <!-- Section 1: general_or_idea -->
    <section id="secIdea">
      <div class="section-head">
        <h2 data-en="🚀 Idea-Stage &amp; Open-Entry Opportunities" data-ar="🚀 فرص تقدر تقدم عليها بأفكار جديدة أو بدون مشروع جاهز">🚀 Idea-Stage &amp; Open-Entry Opportunities</h2>
        <span class="count-pill" id="ideaCount">{len(idea_opps)} items</span>
      </div>
      <div class="cards-grid" id="ideaGrid">
        {idea_cards_html}
      </div>
      <div class="empty-state" id="ideaEmpty">No opportunities match the active filters in this section.</div>
    </section>

    <!-- Section 2: mvp_b2b_saas -->
    <section id="secMvp">
      <div class="section-head">
        <h2 data-en="💼 Working-MVP &amp; B2B SaaS Founder Programs" data-ar="💼 فرص تقدر تقدم عليها بمنتج MVP شغال">💼 Working-MVP &amp; B2B SaaS Founder Programs</h2>
        <span class="count-pill" id="mvpCount">{len(mvp_opps)} items</span>
      </div>
      <div class="cards-grid" id="mvpGrid">
        {mvp_cards_html}
      </div>
      <div class="empty-state" id="mvpEmpty">No opportunities match the active filters in this section.</div>
    </section>

    <!-- Collapsible Rolling Section -->
    <details class="rolling-box">
      <summary>
        <span data-en="♾️ Always-Open Resources &amp; Rolling Programs" data-ar="♾️ موارد ومنح دائمة (Rolling / Always-Open)">♾️ Always-Open Resources &amp; Rolling Programs</span>
        <span class="count-pill" id="rollingCount">{len(rolling_opps)} rolling</span>
      </summary>
      <div class="rolling-inner">
        <div class="cards-grid" id="rollingGrid">
          {rolling_cards_html}
        </div>
      </div>
    </details>

    <!-- Collapsible Near-Miss Section (No-Miss Mode) -->
    <details class="rolling-box" style="margin-top:16px;">
      <summary>
        <span data-en="🔓 Near-Miss Opportunities (Extra Requirements: Legal Entity · Graduates · Adjacent Domain)" data-ar="🔓 فرص حقيقية بشروط إضافية / للمستقبل القريب (شركة مسجلة · خريجين · مجالات أخرى)">🔓 Near-Miss Opportunities (Extra Requirements: Legal Entity · Graduates · Adjacent Domain)</span>
        <span class="count-pill">{len(near_miss_items)} items</span>
      </summary>
      <div class="rolling-inner">
        {near_miss_body}
      </div>
    </details>

    <!-- Collapsible Raw Discovery Inbox (No-Miss Mode) -->
    <details class="rolling-box" style="margin-top:16px;">
      <summary>
        <span data-en="📥 Safety-Net Raw Discovery Inbox (All Collector Candidates Pre-LLM)" data-ar="📥 شبكة الأمان — كل الفرص والفعاليات المرصودة أوتوماتيكياً قبل فلترة الـ AI">📥 Safety-Net Raw Discovery Inbox (All Collector Candidates Pre-LLM)</span>
        <span class="count-pill" id="rawCount">{len(raw_cands)} candidates</span>
      </summary>
      <div class="rolling-inner">
        <p style="margin:0 0 10px;font-size:0.84rem;color:var(--muted);" data-en="Priority-sorted pre-LLM candidates (live events, open Devpost hackathons, incubators, and grants) kept here as an audit safety net so zero genuine candidates are silently lost." data-ar="مرتّبة بالأهم في الوش: فعاليات مصر الحية ثم هاكاثونات Devpost المفتوحة ثم الحاضنات والمنح لضمان عدم ضياع أي فرصة حقيقية.">
          Priority-sorted pre-LLM candidates (live events, open Devpost hackathons, incubators, and grants) kept here as an audit safety net so zero genuine candidates are silently lost.
        </p>
        <div class="raw-controls">
          <input id="rawSearch" class="filter-input" type="search" style="flex:2;min-width:220px;" placeholder="🔍 Filter raw candidates (GDG, Devpost, Cloud, AI, FinTech...)"/>
          <select id="rawWorker" class="filter-select" style="flex:1;min-width:190px;">
            {''.join(raw_worker_options_html)}
          </select>
        </div>
        <div class="raw-list" id="rawList">
          {''.join(raw_rows_html) if raw_rows_html else '<p style="color:var(--muted);">No additional raw candidates in this snapshot.</p>'}
        </div>
      </div>
    </details>

    <!-- Audit Footer -->
    <footer class="audit-footer">
      <h3 data-en="🔍 Transparency &amp; Verification Audit Footer ({_esc(today_cairo)})" data-ar="🔍 تذييل الشفافية والتدقيق (Audit Footer — {_esc(today_cairo)})">🔍 Transparency &amp; Verification Audit Footer ({_esc(today_cairo)})</h3>
      <div class="audit-grid">
        <div>
          <strong>1) Source &amp; Feed Health ({len(feeds_ok)} OK · {len(feeds_failed)} failed{f' · {len(feeds_skipped)} optional Playwright' if feeds_skipped else ''}):</strong>
          <div class="feed-pills">
            {''.join(feed_pills)}
          </div>
          <p style="margin-top:12px;">
            <strong>ملخص الفحص الآلي:</strong> {rss_cand_cnt} مرشح جديد من الخلاصات وDevpost API{link_alert_line}.
          </p>
          <p>
            <strong>المصادر المفحوصة عبر المسارات الخمسة:</strong> {sources_line}
          </p>
        </div>
        <div>
          <strong>2) الفرص المستبعدة في فحص الشروط الصارم ({len(rejected_today) if rejected_today else len(known_rejected)} محفوظة في ذاكرة الاستبعاد):</strong>
          <ul class="audit-list">
            {''.join(rej_items_html)}
          </ul>
        </div>
      </div>
    </footer>
  </div>

  <script>
    (function() {{
      const STORAGE_KEY = 'opportunity_radar_user_states_v6';
      const NOTES_STORAGE_KEY = 'opportunity_radar_user_notes_v6';
      const OVERRIDES_KEY = 'opportunity_radar_score_overrides_v6';
      const THEME_KEY = 'opportunity_radar_theme_v6';
      const LANG_KEY = 'opportunity_radar_lang_v6';
      const SYNC_BASE = (window.location.protocol === 'http:' || window.location.protocol === 'https:') &&
        (window.location.hostname === '127.0.0.1' || window.location.hostname === 'localhost') &&
        window.location.port === '8765'
        ? window.location.origin
        : 'http://127.0.0.1:8765';
      const SERVER_STATES = {json.dumps(initial_states, ensure_ascii=False)};
      const SERVER_NOTES = {json.dumps(initial_notes, ensure_ascii=False)};

      const syncBadge = document.getElementById('syncBadge');
      const syncHint = document.getElementById('syncHint');
      let liveSyncAvailable = false;

      let userStates = {{ ...SERVER_STATES }};
      let userNotes = {{ ...SERVER_NOTES }};
      let scoreOverrides = {{}};
      try {{
        const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{{}}');
        if (saved && typeof saved === 'object') {{
          userStates = {{ ...userStates, ...saved }};
        }}
        const savedNotes = JSON.parse(localStorage.getItem(NOTES_STORAGE_KEY) || '{{}}');
        if (savedNotes && typeof savedNotes === 'object') {{
          userNotes = {{ ...userNotes, ...savedNotes }};
        }}
        const savedOv = JSON.parse(localStorage.getItem(OVERRIDES_KEY) || '{{}}');
        if (savedOv && typeof savedOv === 'object') {{
          scoreOverrides = savedOv;
        }}
      }} catch (_) {{}}

      function persistStates() {{
        try {{
          localStorage.setItem(STORAGE_KEY, JSON.stringify(userStates));
          localStorage.setItem(NOTES_STORAGE_KEY, JSON.stringify(userNotes));
          localStorage.setItem(OVERRIDES_KEY, JSON.stringify(scoreOverrides));
        }} catch (_) {{}}
      }}

      function setSyncStatus(isLive, msg) {{
        liveSyncAvailable = isLive;
        if (syncBadge) {{
          syncBadge.classList.toggle('sync-live', isLive);
          syncBadge.textContent = isLive ? '🟢 Live Sync (:8765)' : '⚪ Local Browser Mode';
        }}
        if (syncHint && msg) {{
          syncHint.textContent = msg;
        }}
      }}

      async function pushMarkToServer(id, payload) {{
        if (!liveSyncAvailable) return;
        try {{
          const res = await fetch(`${{SYNC_BASE}}/api/mark`, {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify({{ id, ...payload }}),
          }});
          if (res.ok && syncHint) {{
            syncHint.textContent = '✓ تم الحفظ الفوري مباشرةً في history.json (Zero-Friction Sync)';
          }}
        }} catch (_) {{
          setSyncStatus(false, 'تعذر الوصول لسيرفر المزامنة — تم الحفظ محلياً في المتصفح.');
        }}
      }}

      async function initLiveSync() {{
        try {{
          const ctrl = new AbortController();
          const timer = setTimeout(() => ctrl.abort(), 1600);
          const resp = await fetch(`${{SYNC_BASE}}/api/state`, {{ signal: ctrl.signal }});
          clearTimeout(timer);
          if (!resp.ok) throw new Error('bad_status');
          const data = await resp.json();
          if (data && data.ok) {{
            // Live history.json is source of truth when connected
            userStates = {{ ...userStates, ...(data.statuses || {{}}) }};
            userNotes = {{ ...userNotes, ...(data.notes || {{}}) }};
            persistStates();
            allCards.forEach(card => {{
              paintCardState(card);
              const inp = card.querySelector('.note-input');
              if (inp && userNotes[card.dataset.id] !== undefined) {{
                inp.value = userNotes[card.dataset.id];
              }}
            }});
            updateTrackedKPI();
            applyFilters();
            setSyncStatus(true, '🟢 المزامنة الفورية متصلة — أي ضغطة على ⭐ / 📝 / 🙈 أو ملاحظة تُحفظ لحظياً في history.json');
            return;
          }}
        }} catch (_) {{}}
        if (window.location.protocol === 'file:') {{
          setSyncStatus(false, '⚪ Offline file:// mode — decisions, notes & AI score overrides save in browser localStorage (use Export decisions.json)');
        }} else {{
          setSyncStatus(false, '⚪ Static report mode — decisions, notes & AI score overrides save locally (use Export decisions.json)');
        }}
      }}

      // Language EN/AR RTL toggle
      const langBtn = document.getElementById('langToggle');
      function applyLang(lang) {{
        const nextLang = lang === 'ar' ? 'ar' : 'en';
        document.documentElement.lang = nextLang;
        document.documentElement.dir = nextLang === 'ar' ? 'rtl' : 'ltr';
        document.querySelectorAll('[data-en][data-ar]').forEach(el => {{
          el.textContent = el.getAttribute('data-' + nextLang);
        }});
      }}
      applyLang(localStorage.getItem(LANG_KEY) || 'en');
      if (langBtn) {{
        langBtn.addEventListener('click', () => {{
          const next = document.documentElement.lang === 'ar' ? 'en' : 'ar';
          localStorage.setItem(LANG_KEY, next);
          applyLang(next);
        }});
      }}

      // Theme toggle
      const themeBtn = document.getElementById('themeToggle');
      function applyTheme(mode) {{
        const isDark = mode === 'dark';
        document.body.classList.toggle('dark', isDark);
        themeBtn.textContent = isDark ? '☀️ Light Mode' : '🌙 Dark Mode';
      }}
      applyTheme(localStorage.getItem(THEME_KEY) || 'light');
      themeBtn.addEventListener('click', () => {{
        const next = document.body.classList.contains('dark') ? 'light' : 'dark';
        localStorage.setItem(THEME_KEY, next);
        applyTheme(next);
      }});

      const searchInput = document.getElementById('searchInput');
      const statusFilter = document.getElementById('statusFilter');
      const trackFilter = document.getElementById('trackFilter');
      const eligFilter = document.getElementById('eligFilter');
      const evFilter = document.getElementById('evFilter');
      const locFilter = document.getElementById('locFilter');
      const myFilter = document.getElementById('myFilter');
      const sortSelect = document.getElementById('sortSelect');
      const resetBtn = document.getElementById('resetBtn');
      const exportBtn = document.getElementById('exportStateBtn');
      const visibleCounter = document.getElementById('visibleCounter');
      const ideaCount = document.getElementById('ideaCount');
      const mvpCount = document.getElementById('mvpCount');
      const rollingCount = document.getElementById('rollingCount');
      const ideaEmpty = document.getElementById('ideaEmpty');
      const mvpEmpty = document.getElementById('mvpEmpty');
      const kpiTracked = document.getElementById('kpiTracked');

      const grids = {{
        idea: document.getElementById('ideaGrid'),
        mvp: document.getElementById('mvpGrid'),
        rolling: document.getElementById('rollingGrid'),
      }};

      const allCards = Array.from(document.querySelectorAll('.opp-card'));

      function paintCardState(card) {{
        const id = card.dataset.id;
        const st = userStates[id] || 'none';
        card.dataset.userStatus = st;
        card.querySelectorAll('.trk-btn[data-action]').forEach(btn => {{
          const act = btn.dataset.action;
          btn.classList.remove('active-saved', 'active-applied', 'active-dismissed');
          if (act === st) btn.classList.add('active-' + act);
        }});
        const fitPill = card.querySelector('.fit-pill');
        const fitNum = card.querySelector('.fit-num');
        const ovBadge = card.querySelector('.override-badge');
        if (fitPill && fitNum && ovBadge) {{
          const baseFit = Number(fitPill.dataset.baseFit || card.dataset.fit || 0);
          const ov = scoreOverrides[id];
          if (ov && typeof ov.score === 'number') {{
            fitNum.textContent = String(ov.score);
            card.dataset.fit = String(ov.score);
            ovBadge.hidden = false;
            fitPill.title = 'Human override: ' + (ov.reason || 'Manual adjustment');
          }} else {{
            fitNum.textContent = String(baseFit);
            card.dataset.fit = String(baseFit);
            ovBadge.hidden = true;
          }}
        }}
        const uRow = document.querySelector(`.urgent-item[data-urgent-id="${{id}}"]`);
        if (uRow) {{
          uRow.classList.toggle('is-done', st === 'applied' || st === 'dismissed');
        }}
      }}

      function updateTrackedKPI() {{
        let applied = 0, saved = 0;
        allCards.forEach(c => {{
          const st = c.dataset.userStatus;
          if (st === 'applied') applied++;
          else if (st === 'saved') saved++;
        }});
        kpiTracked.textContent = `${{applied}} 📝 · ${{saved}} ⭐`;
      }}

      allCards.forEach(card => {{
        paintCardState(card);
        const id = card.dataset.id;
        const noteInp = card.querySelector('.note-input');
        if (noteInp) {{
          if (userNotes[id] !== undefined) noteInp.value = userNotes[id];
          const saveNote = () => {{
            const val = noteInp.value.trim();
            if ((userNotes[id] || '') === val) return;
            userNotes[id] = val;
            persistStates();
            pushMarkToServer(id, {{ note: val }});
          }};
          noteInp.addEventListener('blur', saveNote);
          noteInp.addEventListener('keydown', (e) => {{
            if (e.key === 'Enter') {{ e.preventDefault(); noteInp.blur(); }}
          }});
        }}
        card.querySelectorAll('.trk-btn[data-action]').forEach(btn => {{
          btn.addEventListener('click', () => {{
            const act = btn.dataset.action;
            const nextStatus = (userStates[id] === act) ? 'none' : act;
            userStates[id] = nextStatus;
            persistStates();
            paintCardState(card);
            updateTrackedKPI();
            applyFilters();
            pushMarkToServer(id, {{ status: nextStatus }});
          }});
        }});
        const ovToggle = card.querySelector('.override-toggle-btn');
        const ovPanel = card.querySelector('.override-panel');
        if (ovToggle && ovPanel) {{
          ovToggle.addEventListener('click', () => {{ ovPanel.hidden = !ovPanel.hidden; }});
          const ovScoreInp = ovPanel.querySelector('.override-score-input');
          const ovReasonInp = ovPanel.querySelector('.override-reason-input');
          if (scoreOverrides[id]) {{
            if (ovScoreInp) ovScoreInp.value = String(scoreOverrides[id].score);
            if (ovReasonInp) ovReasonInp.value = scoreOverrides[id].reason || '';
          }}
          ovPanel.querySelector('.override-apply-btn').addEventListener('click', () => {{
            const val = Number(ovScoreInp.value);
            if (Number.isNaN(val) || val < 0 || val > 100) return;
            scoreOverrides[id] = {{
              score: Math.round(val),
              reason: (ovReasonInp.value || '').trim() || 'Manual founder judgment override',
              updated_at: new Date().toISOString(),
            }};
            persistStates();
            paintCardState(card);
            ovPanel.hidden = true;
          }});
          ovPanel.querySelector('.override-reset-btn').addEventListener('click', () => {{
            delete scoreOverrides[id];
            persistStates();
            paintCardState(card);
            ovPanel.hidden = true;
          }});
        }}
        const icsBtn = card.querySelector('.export-ics-btn');
        if (icsBtn) {{
          icsBtn.addEventListener('click', () => {{
            const dt = (icsBtn.dataset.date || '').replace(/-/g, '');
            if (dt.length !== 8) return;
            const ics = [
              'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//OpportunityRadar//HETIC2026//EN',
              'BEGIN:VEVENT', 'UID:' + id + '@opportunity-radar',
              'DTSTART;VALUE=DATE:' + dt,
              'SUMMARY:[Deadline] ' + (icsBtn.dataset.title || 'Opportunity'),
              'DESCRIPTION:Organizer: ' + (icsBtn.dataset.org || '') + '\\nURL: ' + (icsBtn.dataset.url || ''),
              'END:VEVENT', 'END:VCALENDAR'
            ].join('\\r\\n');
            const blob = new Blob([ics], {{ type: 'text/calendar;charset=utf-8' }});
            const a = document.createElement('a');
            a.href = URL.createObjectURL(blob);
            a.download = 'deadline-' + id + '.ics';
            a.click();
            URL.revokeObjectURL(a.href);
          }});
        }}
      }});
      updateTrackedKPI();
      initLiveSync();

      function matches(card) {{
        const q = searchInput.value.trim().toLowerCase();
        const st = statusFilter.value;
        const tr = trackFilter.value;
        const el = eligFilter.value;
        const lo = locFilter.value;
        const my = myFilter.value;
        const ust = card.dataset.userStatus || 'none';

        if (my === 'active' && ust === 'dismissed') return false;
        if (my === 'saved' && ust !== 'saved') return false;
        if (my === 'applied' && ust !== 'applied') return false;
        if (my === 'dismissed' && ust !== 'dismissed') return false;

        if (q && !(card.dataset.search || '').includes(q)) return false;
        if (st !== 'all') {{
          const tokens = (card.dataset.status || '').split(' ');
          if (!tokens.includes(st)) return false;
        }}
        if (tr !== 'all' && card.dataset.track !== tr) return false;
        if (el !== 'all' && card.dataset.elig !== el) return false;
        if (evFilter && evFilter.value !== 'all' && card.dataset.evidence !== evFilter.value) return false;
        if (lo !== 'all') {{
          const locs = (card.dataset.loc || '').split(' ');
          if (!locs.includes(lo)) return false;
        }}
        return true;
      }}

      function sortGrid(gridEl) {{
        const mode = sortSelect.value;
        const cards = Array.from(gridEl.querySelectorAll('.opp-card'));
        cards.sort((a, b) => {{
          const da = Number(a.dataset.days), db = Number(b.dataset.days);
          const fa = Number(a.dataset.fit), fb = Number(b.dataset.fit);
          const na = Number(a.dataset.new), nb = Number(b.dataset.new);
          if (mode === 'fit') return (fb - fa) || (da - db);
          if (mode === 'new') return (nb - na) || (fb - fa) || (da - db);
          return (da - db) || (fb - fa);
        }});
        cards.forEach(c => gridEl.appendChild(c));
      }}

      function applyFilters() {{
        ['idea', 'mvp', 'rolling'].forEach(k => sortGrid(grids[k]));
        let visIdea = 0, visMvp = 0, visRoll = 0;

        grids.idea.querySelectorAll('.opp-card').forEach(c => {{
          const ok = matches(c);
          c.classList.toggle('hidden', !ok);
          if (ok) visIdea++;
        }});
        grids.mvp.querySelectorAll('.opp-card').forEach(c => {{
          const ok = matches(c);
          c.classList.toggle('hidden', !ok);
          if (ok) visMvp++;
        }});
        grids.rolling.querySelectorAll('.opp-card').forEach(c => {{
          const ok = matches(c);
          c.classList.toggle('hidden', !ok);
          if (ok) visRoll++;
        }});

        ideaCount.textContent = visIdea + ' items';
        mvpCount.textContent = visMvp + ' items';
        rollingCount.textContent = visRoll + ' rolling';
        ideaEmpty.style.display = visIdea === 0 ? 'block' : 'none';
        mvpEmpty.style.display = visMvp === 0 ? 'block' : 'none';
        visibleCounter.textContent = `Showing ${{visIdea + visMvp}} dated opportunities (+ ${{visRoll}} rolling resources below)`;
      }}

      [searchInput, statusFilter, trackFilter, eligFilter, evFilter, locFilter, myFilter, sortSelect].forEach(el => {{
        if (!el) return;
        el.addEventListener('input', applyFilters);
        el.addEventListener('change', applyFilters);
      }});

      resetBtn.addEventListener('click', () => {{
        searchInput.value = '';
        statusFilter.value = 'all';
        trackFilter.value = 'all';
        eligFilter.value = 'all';
        if (evFilter) evFilter.value = 'all';
        locFilter.value = 'all';
        myFilter.value = 'active';
        sortSelect.value = 'deadline';
        applyFilters();
      }});

      exportBtn.addEventListener('click', () => {{
        const payload = {{
          exported_at: new Date().toISOString(),
          statuses: userStates,
          notes: userNotes,
          score_overrides: scoreOverrides,
        }};
        const blob = new Blob([JSON.stringify(payload, null, 2)], {{ type: 'application/json' }});
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'decisions.json';
        a.click();
        URL.revokeObjectURL(a.href);
      }});

      const urlParams = new URLSearchParams(window.location.search);
      if (urlParams.get('ev') && evFilter) evFilter.value = urlParams.get('ev');
      if (urlParams.get('elig')) eligFilter.value = urlParams.get('elig');
      if (urlParams.get('status')) statusFilter.value = urlParams.get('status');
      applyFilters();

      if (urlParams.get('cols') === '2') {{
        document.querySelectorAll('.cards-grid').forEach(g => g.classList.add('cols-2'));
      }}
      if (urlParams.get('showcase') === '1') {{
        document.body.classList.add('showcase-mode');
      }}
      const onlyParam = urlParams.get('only');
      if (onlyParam) {{
        const ub = document.getElementById('urgentBanner');
        const tp = document.getElementById('topPicksSection');
        if (ub) ub.style.display = 'none';
        if (tp) tp.style.display = 'none';
        const terms = onlyParam.split(',').map(s => s.trim().toLowerCase()).filter(Boolean);
        const limitN = Number(urlParams.get('limit') || 0);
        let visI = 0, visM = 0, shown = 0;
        allCards.forEach(c => {{
          let match = terms.some(t => (c.dataset.search || '').includes(t));
          if (match && limitN > 0 && shown >= limitN) match = false;
          c.classList.toggle('hidden', !match);
          if (match) {{
            shown++;
            if (grids.idea && grids.idea.contains(c)) visI++;
            if (grids.mvp && grids.mvp.contains(c)) visM++;
          }}
        }});
        if (visI === 0 && document.getElementById('secIdea')) document.getElementById('secIdea').style.display = 'none';
        if (visM === 0 && document.getElementById('secMvp')) document.getElementById('secMvp').style.display = 'none';
      }}
      const openBriefParam = urlParams.get('open_brief');
      if (openBriefParam === '1' || openBriefParam === 'all') {{
        const visCards = allCards.filter(c => !c.classList.contains('hidden'));
        const targets = openBriefParam === 'all' ? visCards : visCards.slice(0, 1);
        targets.forEach(c => {{
          const d = c.querySelector('details.brief-box');
          if (d) d.open = true;
        }});
      }}
      const openOvParam = urlParams.get('open_override');
      if (openOvParam === '1' || openOvParam === 'all' || openOvParam === '2') {{
        const visCards = allCards.filter(c => !c.classList.contains('hidden'));
        const targets = openOvParam === 'all'
          ? visCards
          : (openOvParam === '2' ? visCards.slice(1, 2) : visCards.slice(0, 1));
        targets.forEach(c => {{
          const o = c.querySelector('.override-panel');
          if (o) o.hidden = false;
        }});
      }}

      // Raw Discovery Inbox live filter (No-Miss Mode)
      const rawSearch = document.getElementById('rawSearch');
      const rawWorker = document.getElementById('rawWorker');
      const rawCount = document.getElementById('rawCount');
      const rawRows = Array.from(document.querySelectorAll('#rawList .raw-row'));
      function filterRaw() {{
        if (!rawSearch || !rawWorker) return;
        const rq = rawSearch.value.trim().toLowerCase();
        const rw = rawWorker.value;
        let vis = 0;
        rawRows.forEach(r => {{
          const okW = (rw === 'all' || r.dataset.rawWorker === rw);
          const okQ = (!rq || (r.dataset.rawSearch || '').includes(rq));
          const ok = okW && okQ;
          r.classList.toggle('hidden', !ok);
          if (ok) vis++;
        }});
        if (rawCount) rawCount.textContent = vis + ' candidates';
      }}
      if (rawSearch) rawSearch.addEventListener('input', filterRaw);
      if (rawWorker) rawWorker.addEventListener('change', filterRaw);
    }})();
  </script>
</body>
</html>
"""
