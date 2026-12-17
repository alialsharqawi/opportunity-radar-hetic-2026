#!/usr/bin/env python3
"""
Egypt Opportunity Radar v6.0 — Vertical-Aware Rule Engine (Python 3.10+ stdlib only)

Loads two-layer rules (global + per-vertical overrides) from rules/verticals.json,
compiling and caching regexes per vertical, with clean fallback to built-in v5 defaults
if rules/verticals.json is missing or invalid.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

STATE_DIR = Path(__file__).resolve().parent
RULES_FILE = STATE_DIR / "rules" / "verticals.json"

# Built-in v5 defaults so core remains 100% functional even if rules/verticals.json is missing.
DEFAULT_GLOBAL_RULES: dict[str, list[str]] = {
    "accept_signals": [
        r"\bhackathon\b", r"\bsummit\b", r"\bconference\b", r"\bworkshop\b", r"\bbootcamp\b", r"\bfellowship\b",
        r"\bincubator\b", r"\bincubation\b", r"\bpre-incubation\b", r"\baccelerator\b", r"\bcompetition\b",
        r"\bchallenge\b", r"\bpitch\b", r"demo\s*day", r"\bdevfest\b", r"\bmeetup\b", r"\btech\b", r"\bai\b", r"\bllm\b",
        r"\bagentic\b", r"\bstartup\b", r"\bstartups\b", r"\bgrant\b", r"\bgrants\b", r"\bscholarship\b",
        r"\binnovation\b", r"\bentrepreneur", r"\bfounder\b", r"\bfounders\b", r"\bventure\b", r"\bsaas\b",
        r"\bfintech\b", r"\bb2b\b", r"product\s+management", r"go-to-market", r"\bgtm\b", r"\bfundraising\b",
        r"\binternship\b", r"\binternships\b", r"\bforum\b", r"\bsymposium\b", r"\bcohort\b", r"\bintake\b",
        r"\bapply\s+now\b", r"\bapplications?\s+open\b", r"\bregister\b", r"\bevent\b", r"\bevents\b",
        r"هاكاثون", r"مؤتمر", r"قمة", r"ورشة", r"معسكر", r"حاضنة", r"احتضان", r"مسرعة", r"مسابقة", r"منحة", r"منح", r"زمالة", r"ريادة",
        r"ذكاء\s*اصطناعي", r"تدريب\s*صيفي", r"تدريب\s*عملي", r"فرصة\s*تدريب", r"فعالية", r"فعاليات",
        r"بيزنس", r"مبيعات", r"تمويل", r"استثمار", r"مؤسسين", r"خطة\s*عمل", r"تقديم", r"سجل\s*الآن", r"باب\s*التقديم",
    ],
    "spam": [
        r"\bforex\b", r"binary\s+options", r"crypto\s+trading", r"trading\s+signals", r"day\s+trading",
        r"dropshipping", r"network\s+marketing", r"\bmlm\b", r"get\s+rich", r"manifest\s+wealth",
        r"life\s+coach", r"spiritual\s+healing", r"tarot", r"astrology", r"weight\s+loss", r"zumba",
        r"real\s+estate\s+(investing|sales|broker)", r"property\s+expo", r"pyramids\s+nile\s+petra",
        r"online\s+scams", r"mrcs\s+part\s+b", r"denimsandjeans",
        r"تداول\s+فوركس", r"تسويق\s+شبكي", r"ربح\s+سريع", r"دروبشيبينج", r"كوتشينج\s+حياة", r"تخسيس", r"عقارات",
    ],
    "nav_noise": [
        r"owa/auth", r"email\.", r"webmail", r"questionnaire", r"complaints", r"univ_admin",
        r"/about-us", r"/people/", r"/faculty", r"/academics/", r"/execed", r"/research/excellence",
        r"/sponsorship", r"/corporate-engagement", r"/corporate-innovation", r"/lifelong-learning/?$",
        r"council\s+of\s+education", r"student\s+affairs", r"search\s+for\s+e-?mail",
        r"cooperation\s+protocol", r"minister\s+of\s+", r"president\s+signs",
        r"meet\s+our\s+faculty", r"research\s+approach", r"sponsor\s+our\s+programs",
        r"بريد\s+اعضاء", r"استبيانات", r"مقترحات\s+وشكاوى", r"اختيار\s+قيادات", r"أختيار\s+قيادات",
        r"شهادة\s+اساسيات\s+التحول\s+الرقمي", r"مكافآت\s+تشجيع\s+النشر", r"بروتوكول\s+تعاون",
        r"إنجازات\s+التدريب", r"انجازات\s+التدريب", r"^كل[يية]\s+ال", r"^قطاع\s+شئون", r"^الموقع\s+الإلكتروني\s+لحجز",
    ],
    "link_noise": [
        r"^mailto:", r"^tel:", r"^javascript:", r"^#", r"/login", r"/signin", r"/signup", r"/register$", r"/privacy", r"/terms",
        r"/cookie", r"/about$", r"/contact$", r"/category/", r"/tag/", r"/author/", r"/page/\d",
        r"facebook\.com", r"instagram\.com", r"twitter\.com", r"x\.com",
        r"youtube\.com", r"tiktok\.com", r"linkedin\.com/company/",
    ],
    "generic_link_text": [
        r"view\s+all", r"see\s+all", r"all\s+events", r"more\s+events", r"read\s+more", r"learn\s+more",
        r"upcoming\s+events", r"past\s+events", r"events\s+calendar", r"browse\s+events", r"show\s+more",
        r"home\s*page", r"home", r"events", r"programs", r"news", r"newsroom", r"sustainability", r"undergraduate",
        r"عرض\s+الكل", r"المزيد", r"اقرأ\s+المزيد", r"كل\s+الفعاليات", r"الرئيسية", r"الأخبار",
    ],
    "news_noise": [
        r"\braises\b", r"\braised\b", r"\bsecures\s+\$", r"\bcloses\s+\$", r"\bbags\s+\$", r"\bnets\s+\$", r"\bsnags\s+\$",
        r"\bseries\s+[a-f]\b", r"\bseed\s+round\b", r"\bpre-seed\s+round\b", r"\bseed\s+funding\b", r"\bbridge\s+round\b",
        r"\bacquires\b", r"\bacquired\b", r"\bacquisition\b", r"\bmerger\b", r"\bexpands\s+into\b", r"\bexpansion\s+into\b",
        r"\bappoints\b", r"\bnames\s+new\b", r"\binvestment\s+debut\b", r"\bipo\b", r"\bvaluation\b",
        r"\bhas\s+concluded\b", r"\bconcludes\s+its\b", r"\bawards\s+\$", r"\bannounces\s+winners\b",
        r"جولة\s+استثمارية", r"جولة\s+تمويلية", r"إغلاق\s+جولة", r"تستحوذ\s+على", r"استحواذ", r"تتوسع\s+في", r"تعيين\s+رئيس",
    ],
    "actionable_call": [
        r"\bhackathon\b", r"\bincubator\b", r"\bincubation\b", r"\bpre-incubation\b", r"\baccelerator\b", r"\bfellowship\b",
        r"\bbootcamp\b", r"\bcompetition\b", r"\bchallenge\b", r"\bgrant\b", r"\bscholarship\b", r"\binternship\b", r"\bcourse\b",
        r"\bworkshop\b", r"\bsummit\b", r"\bconference\b", r"\bpitch\b", r"\bcohort\b", r"\bprogramme\b", r"\bprogram\b",
        r"\bapplications?\s+open\b", r"\bapply\s+now\b", r"\bcall\s+for\b", r"\bregister\s+now\b",
        r"\blaunches?\s+.*(program|programme|incubator|accelerator|fund|challenge|hackathon)",
        r"هاكاثون", r"حاضنة", r"احتضان", r"مسرعة", r"مسابقة", r"منحة", r"زمالة", r"معسكر", r"تدريب", r"كورس", r"ورشة", r"قمة", r"مؤتمر",
        r"باب\s+التقديم", r"سجل\s+الآن",
    ],
    "signal_keywords": [
        "hackathon", "incubator", "incubation", "pre-incubation", "accelerator",
        "fellowship", "bootcamp", "founder", "startup", "competition", "challenge",
        "grant", "credits", "scholarship", "summit", "conference", "pitch",
        "demo day", "applications open", "apply now", "call for applications",
        "student", "undergraduate", "youth", "university", "mvp", "idea stage",
        "ai agent", "generative ai", "llm", "fintech", "saas", "devpost", "mlh",
        "techstars", "imagine cup", "hult prize", "startup weekend", "egypt", "cairo", "mena",
        "هاكاثون", "حاضنة", "احتضان", "ما قبل الاحتضان", "مسرعة", "مسابقة",
        "منحة", "زمالة", "معسكر", "ريادة الأعمال", "ريادة أعمال", "شركات ناشئة",
        "طلاب", "جامعات", "تقديم", "سجل الآن", "باب التقديم", "ذكاء اصطناعي",
        "قمة", "مؤتمر", "فعالية", "انطلاق", "كريتيفا", "إيتيدا", "رواد النيل", "مصر",
    ],
}


def _compile_union(patterns: list[str], anchored: bool = False) -> re.Pattern[str]:
    cleaned = [str(p) for p in patterns if p]
    if not cleaned:
        return re.compile(r"(?!)")
    joined = "|".join(cleaned)
    if anchored:
        joined = f"^(?:{joined})$"
    else:
        joined = f"(?:{joined})"
    return re.compile(joined, re.IGNORECASE)


def _load_rules_config() -> dict[str, Any]:
    if not RULES_FILE.exists():
        return {"version": 1, "global": DEFAULT_GLOBAL_RULES, "verticals": {}}
    try:
        data = json.loads(RULES_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("global"), dict):
            return {"version": 1, "global": DEFAULT_GLOBAL_RULES, "verticals": {}}
        return data
    except Exception:
        return {"version": 1, "global": DEFAULT_GLOBAL_RULES, "verticals": {}}


@dataclass(frozen=True)
class RuleSet:
    vertical: str
    accept_re: re.Pattern[str]
    spam_re: re.Pattern[str]
    nav_noise_re: re.Pattern[str]
    link_noise_re: re.Pattern[str]
    generic_link_text_re: re.Pattern[str]
    news_noise_re: re.Pattern[str]
    actionable_call_re: re.Pattern[str]
    signal_keywords: tuple[str, ...]
    require_actionable: bool = False

    def is_spam(self, text: str) -> bool:
        return bool(self.spam_re.search(text or ""))

    def is_nav_noise(self, text: str) -> bool:
        return bool(self.nav_noise_re.search(text or ""))

    def is_link_noise(self, href: str) -> bool:
        return bool(self.link_noise_re.search(href or ""))

    def is_generic_link_text(self, text: str) -> bool:
        return bool(self.generic_link_text_re.match((text or "").strip()))

    def has_accept_signal(self, text: str) -> bool:
        return bool(self.accept_re.search(text or ""))

    def is_news_noise(self, text: str) -> bool:
        return bool(self.news_noise_re.search(text or ""))

    def has_actionable_call(self, text: str) -> bool:
        return bool(self.actionable_call_re.search(text or ""))

    def keyword_hits(self, title: str, snippet: str) -> list[str]:
        haystack = f"{title} {snippet}".lower()
        return [kw for kw in self.signal_keywords if kw in haystack]


@lru_cache(maxsize=16)
def get_rules(vertical: str = "tech") -> RuleSet:
    cfg = _load_rules_config()
    g = cfg.get("global", {})
    v_map = cfg.get("verticals", {})
    v_cfg = v_map.get(vertical, {}) if isinstance(v_map, dict) else {}
    if not isinstance(v_cfg, dict):
        v_cfg = {}

    def merged(base_key: str, override_key: str | None = None, extra_key: str | None = None) -> list[str]:
        if override_key and isinstance(v_cfg.get(override_key), list):
            base = list(v_cfg[override_key])
        else:
            base = list(g.get(base_key) or DEFAULT_GLOBAL_RULES.get(base_key, []))
        if extra_key and isinstance(v_cfg.get(extra_key), list):
            base.extend(v_cfg[extra_key])
        return base

    sig_kw = [str(k).lower() for k in merged("signal_keywords", extra_key="signal_keywords_extra") if k]

    return RuleSet(
        vertical=vertical,
        accept_re=_compile_union(merged("accept_signals", extra_key="accept_signals_extra")),
        spam_re=_compile_union(merged("spam", extra_key="spam_extra")),
        nav_noise_re=_compile_union(merged("nav_noise", extra_key="nav_noise_extra")),
        link_noise_re=_compile_union(merged("link_noise", extra_key="link_noise_extra")),
        generic_link_text_re=_compile_union(merged("generic_link_text", extra_key="generic_link_text_extra"), anchored=True),
        news_noise_re=_compile_union(merged("news_noise", override_key="news_noise")),
        actionable_call_re=_compile_union(merged("actionable_call", extra_key="actionable_call_extra")),
        signal_keywords=tuple(dict.fromkeys(sig_kw)),
        require_actionable=bool(v_cfg.get("require_actionable", False)),
    )


def clear_rules_cache() -> None:
    get_rules.cache_clear()
