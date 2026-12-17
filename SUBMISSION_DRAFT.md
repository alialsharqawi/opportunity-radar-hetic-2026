# Devpost Submission Draft & Pre-Submit Kit

> Synchronized with `COPY_TO_DEVPOST.md` and `AI_DISCLOSURE.md` for the **HETIC 2026 "AI Agents for Founders Challenge"** (Deadline: Dec 18, 2026, 5:00 PM Europe/Paris / 6:00 PM Cairo).

---

## AI Disclosure Statement

### 1. Runtime AI Models (Submission Execution)
- **Runtime Cost Budget:** **`$0.00`** (no paid API keys or subscription CLIs are required or used at runtime).
- **Deterministic Core & Static Judge Demo (`0` LLM calls):** `radar_collectors.py`, `radar_rules.py`, `radar_helper.py`, and `radar_render.py` handle 122-source collection, regex noise filtering, canonical + fuzzy deduplication, scoring, HTTP `403` graceful degradation, and rendering `docs/index.html` (`162` real sanitized opportunities) with `0` LLM tokens.
- **Open-Weight Worker Adapter (`llm_adapter.py`):** Executes the 6 Stage 1 worker prompts + optional Stage 2 synthesizer strictly via **local Ollama** (`qwen2.5:7b` / `llama3.1:8b` / `mistral:7b` at `http://127.0.0.1:11434`, `$0.00`) or any user-configured free-tier OpenAI-compatible endpoint (`RADAR_LLM_PROVIDER=openai_compat`) with Pydantic v2 bounded retries; zero `agy` calls exist in this repository.
- **Pre-Rendered Snapshot Provenance & Projected Live Usage:** Because `ollama` is not installed on the build host (`ollama_not_installed`), live Ollama calls were not executed here (`estimate_live_llm_budget()` projects `~1,650` prompt + `~950` completion tokens per eligible slice item at `$0.00`). Note transparently that the static snapshot (`data/snapshot_enriched.json` / `docs/index.html`) captures a **full accumulated multi-source sweep** (`902` items, not daily volume) exported from the earlier personal prototype sweep (`~/.opportunity_radar` using `agy` / `gemini-4-hydrogen-high`), sanitized of all personal/third-party PII, and re-deduplicated/rendered cleanly by the ported Python modules.

### 2. AI-Assisted Building Tools (Development & Prototyping)
- **Engineering & Refactoring:** **`Gemini 4 Hydrogen High`** (via Antigravity IDE assistant) was used to port the real 122-source system, build `llm_adapter.py`, implement fuzzy near-duplicate collapsing (including bilingual AR/EN matches) and HTTP `403` `UNVERIFIED_BLOCKED` handling, add EN/AR RTL + Bidi isolation + score-override UI controls, sanitize the real snapshot, and write tests/docs.
- **Original Prototype Origin (`[VERIFY]`):**
  - `[VERIFY]` Originated from a separate local prototype (`~/.opportunity_radar`) that used the `agy` CLI (`gemini-4-hydrogen-high`) for Stage 1/2 prompts; all `agy` invocations and personal data were stripped from the ported runtime.
  - `[VERIFY]` Confirm against the HETIC 2026 Devpost `Overview` tab **Equal Access AI Policy** before submitting.

---

## Time-Saved Report

All time-saved figures below are **transparent, conservative tiered estimates** derived from explicitly stated, configurable assumptions on a **full accumulated multi-source sweep snapshot** (`902` total items in `data/snapshot_enriched.json` + `data/snapshot_digest.json`, explicitly noted as an accumulated sweep—not daily volume):

- **Assumed Tiered Manual Baseline (Before):**
  - **`4.0 min` per substantive listing** (`162` open + `29` near-miss = `191` items: opening link, checking dupes, verifying deadline/timezone, reading fine print, checking cash vs. non-cash terms).
  - **`0.5 min` quick-skim triage per noise/raw item** (`218` rejected + `493` raw discovery inbox = `711` items).
- **Assumed Agent-Assisted + Human Checkpoint (After):** **`0.0 min`** for auto-collapsed/filtered/bucketed items (`10` duplicate pairs collapsed + `218` rejected + `29` near-miss + `493` raw inbox) + **`1.0 min`** human checkpoint per ready/conditional card (`129` cards: skim Fine Print Check, 5Q Brief, Why You Might Skip, decide) + **`2.5 min`** manual verification per `UNVERIFIED_BLOCKED` card (`33` HTTP 403 cards).

| Scenario | Sweep Scope & Breakdown | Filtered / Collapsed / Bucketed | Actionable Surfaced | Manual Baseline (Before) | Agent + Human Checkpoint (After) | Net Time Saved (Assumed) |
|---|---|---|---|---:|---:|---:|
| **Real Sanitized Snapshot** *(Full Accumulated Sweep)* | 902 items (`191` substantive · `711` noise/inbox) | 10 dupes + 218 rejected + 29 near-miss + 493 inbox | **162** (`129` ready/cond. + `33` `UNVERIFIED_BLOCKED`) | `(191×4.0m) + (711×0.5m) =` **1,119.5 min** (`18.7 hrs`) | `(129×1.0m) + (33×2.5m) =` **211.5 min** (`3.5 hrs`) | **~908.0 min (~15.1h · 81%)** |
| **Weekly 100-Item Batch** *(illustrative, same tiered model)* | 100 items (`21` substantive [18 open + 3 near-miss] · `79` noise/inbox) | ~24 rejected + ~55 inbox + ~3 near-miss | **~18** (`15` ready/cond. + `3` blocked) | `(21×4.0m) + (79×0.5m) =` **123.5 min** | `(15×1.0m) + (3×2.5m) =` **22.5 min** | **101.0 min (~1.7h/wk · 82%)** |

---

## Human Judgment

| What the Agent Does | What the Human Decides | Why |
|---|---|---|
| Collects across 122 sources, strips nav/spam via `radar_rules.py`, canonicalizes URLs, and collapses near-duplicates (`172 → 162`). | Audits the `Rejected` and `Raw Discovery Inbox` sections if desired and tunes `profile.json` keywords. | Mechanical triage across 122 portals is error-prone; deterministic Python filters noise at `0` token cost. |
| Evaluates eligibility flags (`undergrad`, `requires_company`, `is_free`), routes blockers to `Near-Miss` (`29`), and computes baseline `fit_score`. | Decides whether a conditional restriction or non-cash benefit is still strategically worth applying for. | Strategic ROI trade-offs depend on the founding team's goals, not static rules. |
| Tags HTTP `403`/WAF/timeout entries (`33` items) as `UNVERIFIED_BLOCKED` (`Blocked · Manual Check`) without guessing deadlines/prizes. | Opens blocked links manually when promising or dismisses them. | Prevents silent AI hallucination of rules on anti-bot portals. |
| Surfaces **Fine Print Check**, **5-Question Deep Event Brief**, and **"Why You Might Skip"** risk note on every card. | Sets final tracker state (`Save` / `Applied` / `Dismiss`), writes Quick Notes, and can **Override AI Score + Reason** before exporting `decisions.json`. | Keeps the human founder accountable as final decision-maker with an auditable trail. |

---

## Responsible AI

- **Data Sources & Privacy (Rule #4):** All `122` configured sources in `feeds.json`, `sources_egypt.json`, `telegram_channels.txt`, and `radar_collectors.py` are public opportunity portals, feeds, channels, and APIs. The bundled `data/snapshot_enriched.json` + `data/snapshot_digest.json` snapshot strips all personal `user_status`/`user_notes`, personal profile references, and third-party contact info (`wa.me/`, WhatsApp links, Eastern Arabic numerals, phone numbers, personal-domain emails like `@gmail.com`/`@yahoo.com`/`@outlook.com`/`@hotmail.com`, and personal `@handles` — verified clean by `pytest` + PCRE2 scans).
- **Known Limitations:**
  - *HTTP 403 / Anti-Bot Walls:* `33` live Devpost/portal entries in the snapshot returned HTTP `403` during automated link checks; Opportunity Radar intentionally refuses to bypass WAFs and flags them `UNVERIFIED_BLOCKED`.
  - *Language & Timezone Assumptions:* Snapshot dates reflect the `2026-12-17` `Africa/Cairo` run; rolling intakes can close early without notice.
- **Potential Bias:**
  - *Keyword & Regional Bias:* `compute_fit_score()` boosts configured `boost_keywords` and `preferred_cities`, and mixes English/Arabic source feeds; users outside those regions should customize `profile.json` and `sources_egypt.json`.
- **Explicit Failure Cases & Safe Fallbacks:**
  - *Worker Failure / Timeout:* `run_radar.sh` quarantines partial JSONs (`.partial.json`) and passes `--keep-missing` to `merge` so existing open records are preserved.
  - *HTTP 403 / Timeout:* `check_opportunity_link()` and `prefetch_candidate_page_status()` set `blocked=True` and force `UNVERIFIED_BLOCKED`.
  - *Malformed LLM JSON:* `llm_adapter.py` enforces Pydantic schemas with `max_retries=2` before failing safely.

---

## What's Next

Next, we will ship **v8-Lite Onboarding + `Domain × Region Source Packs`**, letting any builder spin up a verified opportunity radar for a new domain or region via a source-seeder agent instead of hand-maintaining URLs. Because every feed mixes public portals, Telegram alerts, and RSS signals into one noisy stream, scaling vetted packs is the fastest path to universal founder coverage. Once sufficient verified builder shortlists exist, Opportunity Radar evolves into a **High-Intent Two-Sided Opportunity Platform ("Anti-Feed")**, connecting ecosystem organizers directly with relevant, pre-qualified student builders through structured proof-of-work signals rather than algorithmic social-media ads. That closes the loop between discovering niche opportunities (`$0.00` client-side triage) and helping genuine programs reach the right teams without spam.

---

## Demo Video Script (2:45 — Strictly ≤ 3:00)

- **0:00 – 0:25 | Hook & Problem:** Show cluttered portals. *"Student founders waste hours checking 100+ portals, duplicate posts, and AI tools that guess rules on HTTP 403 pages. Opportunity Radar is a real 122-source hybrid system refactored to run on open-weight models for `$0.00` with human critical thinking built in."*
- **0:25 – 0:55 | CLI & Tests:** Run `.venv/bin/pytest -v` (`10 passed`) and `python radar_helper.py render --enriched data/snapshot_enriched.json --digest data/snapshot_digest.json --output dist/radar_report.html`. Note `172 → 162` real duplicates collapsed (including bilingual AR/EN duplicates like GDG AAST) and `33` HTTP `403` items flagged `UNVERIFIED_BLOCKED`.
- **0:55 – 1:40 | Inside the Real Report & Time-Saved Funnel:** Open `https://alialsharqawi.github.io/opportunity-radar-hetic-2026/`. Show the Hero KPI strip (`902`-item accumulated sweep → `162` surfaced, `29` Closing ≤ 7d matching the Closing Soon banner, `~15.1h (81%)` conservative tiered time saved), `Top 3 Picks`, and filter to `Evidence: Blocked (Manual Check)` to highlight `Creators AI Winter Challenge` (`HTTP 403`, zero guessed rules).
- **1:40 – 2:25 | Human Judgment Checkpoint:** Inspect `DevFest Cairo 2026` (`Collapsed duplicate` badge + `Fine Print Check` + `Why You Might Skip` tight-deadline warning + expanded `Deep Event Brief`), then click **✏️ Override Score**, enter a custom score + reason, add a Quick Note, click `⬇ .ics`, and click **💾 Export decisions.json**.
- **2:25 – 2:45 | Bilingual RTL & Disclosure:** Click **🌐 EN / AR** to demonstrate instant RTL switching, briefly show `docs/architecture.png` + `AI_DISCLOSURE.md`, and close.
