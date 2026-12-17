# AI & Open-Source Disclosure (`AI_DISCLOSURE.md`)

> **Transparency Notice (HETIC 2026 Rules #4 & #7):**  
> This document is synchronized with `SUBMISSION_DRAFT.md` and `COPY_TO_DEVPOST.md`. Items marked **`[VERIFY]`** require manual confirmation by the student team against the official Devpost `Overview` tab **Equal Access AI Policy** prior to submission.

---

## 1. Runtime AI Models (Submission Execution)

- **Runtime Cost Budget:** **`$0.00`** (no paid API keys or subscription CLIs are required or used as defaults at runtime).
- **Deterministic Pre-Step & Offline Snapshot Mode (`0` LLM calls):**
  - `radar_collectors.py`, `radar_rules.py`, `radar_helper.py`, and `radar_render.py` run deterministically (`0` LLM tokens) for 122-source collection, regex noise filtering, URL canonicalization, fuzzy near-duplicate collapsing, scoring, HTTP `403` degradation, and rendering `docs/index.html`.
- **Live Runtime Adapter (`llm_adapter.py`):**
  - **Default:** Local open-weight **Ollama** (`RADAR_LLM_PROVIDER=ollama`, configurable via `OLLAMA_MODELS` / `RADAR_LLM_MODEL`, e.g., `qwen2.5:7b`, `llama3.1:8b`, `mistral:7b` at `http://127.0.0.1:11434`), **`$0.00` runtime cost**.
  - **Optional:** Any user-configured free-tier OpenAI-compatible endpoint (`RADAR_LLM_PROVIDER=openai_compat`, `RADAR_OPENAI_BASE_URL`, `RADAR_LLM_MODEL`, `RADAR_OPENAI_API_KEY`).
- **Projected Live Token Budget & Pre-Rendered Snapshot Provenance:**
  - Build environment check: `ollama` is **not installed** (`ollama_not_installed`, `http://127.0.0.1:11434` inactive) and `/home` has `17G` free; no large weights were downloaded.
  - **Runtime Provenance vs. Static Demo Snapshot:** Inside this repository, `llm_adapter.py` executes strictly via local open-weight **Ollama** or a **free-tier OpenAI-compatible endpoint** (`$0.00` runtime cost; zero `agy` calls exist anywhere in this codebase). The bundled pre-rendered static judge preview (`data/snapshot_enriched.json` / `docs/index.html`) captures a **full accumulated multi-source sweep** (`902` items, not daily volume) exported from the earlier personal prototype run (`~/.opportunity_radar` using `agy` / `gemini-4-hydrogen-high`), stripped of all personal/third-party PII, and re-deduplicated/rendered deterministically via `radar_helper.py` + `radar_render.py`.
  - Projected live Ollama budget (`estimate_live_llm_budget()` in `llm_adapter.py`): deterministic pre-filtering and deduplication eliminate expired/noise/duplicate items (`218` rejected + `10` duplicate pairs collapsed + `493` unpromoted raw inbox items), so only bounded Stage 1 slices (`162` surfaced / up to `50` unseen candidates per worker) invoke `llm_adapter.py` (`~1,650` prompt + `~950` completion tokens per batch call at `$0.00` local cost).

---

## 2. AI-Assisted Building Tools (Development & Prototyping)

- **Competition Refactoring & Porting (`feat/real-radar-port`):**
  - **`Gemini 4 Hydrogen High`** (via Antigravity IDE assistant) was used to port the codebase from the personal prototype, replace hardcoded paths and `agy` CLI calls with `llm_adapter.py`, implement fuzzy near-duplicate collapsing and HTTP `403` `UNVERIFIED_BLOCKED` handling, add the EN/AR RTL toggle and score-override checkpoints in `radar_render.py`, sanitize the real snapshot, and write `pytest` tests and documentation.
- **Original Local Prototype History — `[TEAM MUST VERIFY]`:**
  - [ ] `[VERIFY]` The real system originated as a local prototype (`~/.opportunity_radar`) that ran the 6 Stage 1 prompts and optional Stage 2 synthesizer using the `agy` CLI (`gemini-4-hydrogen-high`). Confirm that all `agy` calls, personal `profile.json` details, `.env`/`notify.env` tokens, and private notes have been cleanly removed from `~/opportunity-radar-hetic-2026`.
  - [ ] `[VERIFY]` Check the exact **Equal Access AI Policy** on the HETIC 2026 Devpost **Overview** tab: confirm that declaring `Gemini 4 Hydrogen High` (IDE coding assistant), the prior `agy` prototype origin, and the `$0.00` local Ollama / deterministic runtime satisfies all rules, and ensure Devpost matches this file word-for-word.
  - [ ] `[VERIFY]` Confirm all 2–4 student teammates have reviewed and approved this disclosure and the sanitized snapshot (`docs/index.html`) before submitting.

---

## 3. Pre-Existing Open-Source Libraries & Components (Rule #4)

| Component | License | Role in Submission |
|---|---|---|
| Python 3.10+ Standard Library (`urllib`, `json`, `re`, `html`, `argparse`, `zoneinfo`, `difflib`, `hashlib`, `xml.etree`) | PSF | 122-source HTTP/RSS/Telegram collectors, regex rules, URL/fuzzy dedup, `JsonStore`, and HTML rendering. |
| `pydantic` (`>=2.7,<3.0`) | MIT | Strict schema validation & bounded retries in `llm_adapter.py`. |
| `PyYAML` (`>=6.0,<7.0`) | MIT | Config tooling support. |
| `pytest` (`>=8.0,<10.0`, dev/test only) | MIT | Automated verification suite (`tests/`). |
| Optional extras (graceful fallback when absent): `playwright`, `fastembed`, `psycopg3` | Apache-2.0 / MIT / LGPL-3.0 | Optional JS-portal rendering, local 384-dim semantic clustering, and optional Postgres/pgvector storage. |
