#!/usr/bin/env python3
"""
Egypt Opportunity Radar v6.0 — Local Multilingual Embeddings (fastembed ONNX)
Uses `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384-dim, Arabic + English,
zero API keys) cached under `.cache/fastembed`. Degrades gracefully when fastembed is absent.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
from typing import Any

STATE_DIR = Path(__file__).resolve().parent
CACHE_DIR = STATE_DIR / ".cache" / "fastembed"
MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_DIM = 384

_EMBEDDER: Any = None


def is_available() -> bool:
    return importlib.util.find_spec("fastembed") is not None


def _get_embedder() -> Any:
    global _EMBEDDER
    if _EMBEDDER is not None:
        return _EMBEDDER
    from fastembed import TextEmbedding  # type: ignore

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _EMBEDDER = TextEmbedding(model_name=MODEL_NAME, cache_dir=str(CACHE_DIR))
    return _EMBEDDER


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    if not is_available():
        return []
    model = _get_embedder()
    cleaned = [t.strip() or "opportunity" for t in texts]
    vectors = list(model.embed(cleaned))
    return [[float(x) for x in vec] for vec in vectors]


def opportunity_embed_text(rec: dict[str, Any]) -> str:
    brief = rec.get("brief") if isinstance(rec.get("brief"), dict) else {}
    parts = [
        str(rec.get("title") or "").strip(),
        str(rec.get("org") or "").strip(),
        str(brief.get("what_and_goal") or "").strip(),
        str(rec.get("location") or "").strip(),
        str(rec.get("benefits") or "").strip()[:180],
    ]
    return " | ".join(p for p in parts if p)


def embed_opportunity(rec: dict[str, Any]) -> list[float]:
    vecs = embed_texts([opportunity_embed_text(rec)])
    return vecs[0] if vecs else []


def profile_embed_text(profile: dict[str, Any]) -> str:
    owner = profile.get("owner") if isinstance(profile.get("owner"), dict) else {}
    parts: list[str] = []
    if owner.get("role"):
        parts.append(str(owner["role"]))
    for key in ("skills", "interests_scope", "boost_keywords"):
        vals = profile.get(key) or []
        if isinstance(vals, list) and vals:
            parts.append(", ".join(str(v) for v in vals[:30]))
    cities = owner.get("preferred_cities") or profile.get("governorates") or []
    if isinstance(cities, list) and cities:
        parts.append(", ".join(str(c) for c in cities[:16]))
    return " | ".join(p for p in parts if p) or "Egypt tech startup hackathon internship grant"


def embed_profile(profile: dict[str, Any]) -> list[float]:
    vecs = embed_texts([profile_embed_text(profile)])
    return vecs[0] if vecs else []


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)
