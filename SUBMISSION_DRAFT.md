# Devpost Submission Draft & Pre-Submit Kit

> Ready-to-edit draft for the **HETIC 2026 "AI Agents for Founders Challenge"** (Deadline: Dec 18, 2026, 5:00 PM Europe/Paris / 6:00 PM Cairo).  
> The four standalone headings below (`AI Disclosure Statement`, `Time-Saved Report`, `Human Judgment`, `Responsible AI`) are formatted for direct copy-paste into Devpost.

---

## 1. Devpost `Project Details` Draft

### Tagline
Frugal, deterministic-first opportunity radar that deduplicates founder programs, refuses to hallucinate on blocked pages, and enforces critical thinking before you apply.

### Inspiration
Student founders lose hours every week scanning scattered hackathon directories, grant portals, and startup newsletters. Worse, naive AI scrapers create two costly errors: surfacing near-duplicate events under slightly different titles, and guessing deadlines or prizes when a portal returns HTTP `403` anti-bot blocks. We built **Opportunity Radar** to automate the repetitive triage while keeping **human critical thinking** at the center of every go/no-go decision.

### What it does
- **Deterministic Filtering & Near-Duplicate Collapsing:** Normalizes tracking URLs, collapses near-duplicate events across titles/organizers/date windows, converts deadlines to the founder's timezone, removes expired/spam listings, and distinguishes real cash awards from `$0` non-cash badge events or cloud credits.
- **Graceful HTTP 403 Degradation:** Blocked or timed-out pages are never guessed as `rolling`; they are tagged `UNVERIFIED_BLOCKED` (`Blocked - Manual Check Required`) and routed to manual human review.
- **Critical Thinking & Human Judgment Workbench:** Every card displays a **Fine Print Check** + raw source excerpt, a **5-Question Deep Event Brief**, a **Devil's Advocate** ("Why You Might Skip This") red-flag callout, and a **Human-in-the-Loop Decision Gate** (`Save`, `Applied`, `Dismiss`, `.ics` calendar export, Quick Note, **Override AI Score + Reason**, and exportable `decisions.json`).
- **Zero-Cost Portability:** Runs 100% offline via `--demo` (zero API keys, zero network) or live against local open-weight Ollama (`$0.00` runtime cost) or any free-tier OpenAI-compatible endpoint.

### How we built it
- **Deterministic Core (`src/deterministic.py`):** Pure Python handling URL canonicalization, blended token-Jaccard + `SequenceMatcher` near-duplicate collapsing, `zoneinfo` deadline parsing, currency/prize classification, weighted scoring, and HTTP error classification.
- **Model-Agnostic Frugal AI Layer (`src/llm_provider.py` + `src/schemas.py`):** Pydantic v2 schema enforcement with bounded retries (`max_retries=2`), per-run telemetry (deterministic steps, skipped LLM calls, tokens, latency, `$0.00` cost), and a live token-budget projector.
- **Static Judge-Ready UX (`src/report_renderer.py`):** Self-contained HTML5 report (`dist/demo_report.html` and GitHub Pages `docs/index.html`) defaulting to English with an instant **EN / AR RTL** toggle and `localStorage` decision persistence.

---

## AI Disclosure Statement

### 1. Runtime AI Models (Submission Execution)
- **Runtime Budget:** **`$0.00`** (zero paid API subscriptions or commercial model calls required at runtime).
- **Offline Demo Mode (`--demo`, default judge quickstart):** **`0` LLM calls** and **`0` tokens** (`provider: demo`, `model: deterministic-demo`). All deduplication, timezone parsing, prize extraction, eligibility gating, 5-question briefs, and Devil's Advocate flags execute deterministically in Python.
- **Live Open-Weight Mode (`--provider ollama`, default live config):** Configured in `.env.example` for local open-weight inference (`qwen2.5:7b` / `llama3.1` / `mistral` via `http://127.0.0.1:11434`) or any user-supplied free-tier OpenAI-compatible endpoint (`--provider openai_compat`).
- **Projected vs. Measured Live Token Usage:** Because Ollama is not installed on the build environment (`ollama_not_installed`), live Ollama calls were not executed here; instead, the pipeline logs an explicit **projected budget** for the 22-item dataset: deterministic pre-filtering skips `6/22` items (`1` duplicate, `2` expired/excluded, `2` `UNVERIFIED_BLOCKED`, `1` low-fit `<45`), leaving **`16/22` eligible LLM calls** (`~7,680` prompt + `~3,520` completion tokens at an assumed `~480` prompt / `~220` completion tokens per call, **`$0.00` local cost**).

### 2. AI-Assisted Building Tools (Development & Prototyping)
- **Submission Refactoring & Engineering:** **`Gemini 4 Hydrogen High`** (via Antigravity IDE assistant) was used to help design and refactor the clean public architecture (`src/`), build the English/Arabic HTML report UX, implement `pytest` coverage, and draft documentation.
- **Prior Local Prototype Origin (`[VERIFY]`):**
  - `[VERIFY]` This repository was refactored from an earlier personal/local prototype (`~/.opportunity_radar`) that used the `agy` CLI (`gemini-4-hydrogen-high`) for multi-worker scraping synthesis. All `agy` and proprietary dependencies were removed from this submission's runtime.
  - `[VERIFY]` Human team to confirm final wording against the official HETIC 2026 Devpost `Overview` tab **Equal Access AI Policy** before submitting.

---

## Time-Saved Report

All time savings below are **transparent, formula-driven estimates** based on explicitly stated, configurable assumptions (not empirical laboratory benchmarks):

- **Assumed Manual Baseline (Before):** **`4.0 min` per raw listing** (`1.0m` open link & check duplicates + `0.75m` verify deadline/timezone + `1.25m` read fine print & cash vs. `$0` prize rules + `1.0m` risk triage & logging).
- **Assumed Agent-Assisted + Human Checkpoint (After):** **`0.0 min`** for auto-collapsed duplicates and auto-filtered expired/spam items + **`1.0 min`** human checkpoint per ready/conditional card (skim 5Q brief, Fine Print Check, Devil's Advocate, decide) + **`2.5 min`** manual link verification per `UNVERIFIED_BLOCKED` card.

| Scenario | Raw Scanned | Collapsed / Filtered | Actionable Surfaced | Manual Baseline (Before) | Agent + Human Checkpoint (After) | Net Time Saved (Assumed) |
|---|---:|---:|---|---:|---:|---:|
| **Bundled Demo Batch** | 22 | 1 dupe + 2 filtered | **19** (`17` ready/cond. + `2` blocked) | `22 × 4.0m =` **88.0 min** | `(17 × 1.0m) + (2 × 2.5m) =` **22.0 min** | **66.0 min (75.0%)** |
| **Illustrative Scaled Week** *(using demo ratios)* | 100 | ~5 dupes + ~9 filtered | **~86** (`77` ready/cond. + `9` blocked) | `100 × 4.0m =` **400.0 min** | `(77 × 1.0m) + (9 × 2.5m) =` **99.5 min** | **300.5 min (~5.0 hrs/wk)** |

---

## Human Judgment

| What the Agent Does | What the Human Decides | Why |
|---|---|---|
| Canonicalizes URLs, collapses near-duplicates, parses timezone deadlines, and filters expired/spam items. | Reviews the `Filtered Out Audit Log` if desired and adjusts `founder_profile.yaml` keywords/constraints. | Mechanical hygiene is error-prone for humans; deterministic Python handles it reliably at `0` token cost. |
| Classifies cash vs. credits vs. `$0` non-cash prizes and checks eligibility flags against founder profile. | Evaluates whether non-cash prestige/mentorship or a conditional blocker (e.g., team size) is worth pursuing. | Strategic trade-offs (portfolio value vs. cash runway) depend on founder context, not regexes. |
| Flags HTTP `403` / WAF / timeout pages as `UNVERIFIED_BLOCKED` with zero guessed fields. | Opens the blocked URL manually if the title looks promising, or dismisses it. | Prevents silent AI hallucination of deadlines or prize pools on anti-bot portals. |
| Surfaces **Fine Print Check** + excerpt, **5-Question Brief**, **Devil's Advocate** red flags, and a baseline `fit_score`. | Sets final status (`Save` / `Applied` / `Dismiss`), writes Quick Notes, and can **Override AI Score + Reason** before exporting `decisions.json`. | Keeps the founder accountable as the final decision-maker with an auditable reasoning trail. |

---

## Responsible AI

- **Data Sources & Privacy (Rule #4):** The bundled `data/demo_opportunities.json` dataset and `config/personas/*.yaml` files are 100% synthetic/public-style test cases. Zero third-party personal data, private emails, cookies, or credentials are stored or processed; an automated `pytest` leak check (`tests/test_pipeline_and_safety.py`) enforces this on every run.
- **Known Limitations:**
  - *HTTP 403 / Anti-Bot Walls:* Live portals protected by strict WAFs (e.g., Cloudflare/Devpost-style blocks) cannot be read automatically without bypassing protections, so we intentionally halt extraction and flag `UNVERIFIED_BLOCKED`.
  - *Timezone & Stale Snapshot Risk:* Deadlines parsed from snapshots reflect the snapshot's reference clock and configured timezone (`Europe/Paris` default); rolling intakes may close early without notice.
- **Potential Bias:**
  - *Language & Geography Skew:* Keyword-boost scoring favors English-language listings and the user's configured `preferred_locations`, which could under-rank valid opportunities phrased in other languages or regions unless keywords are localized.
  - *Track/Cash Bias:* Weighted scoring rewards verified cash prizes (`+6` to `+10`) and penalizes `$0` non-cash events (`-6`), which can under-value high-signal non-cash fellowships unless a human overrides the score.
- **Explicit Failure Cases & Safe Fallbacks:**
  - *HTTP 403 / Timeout:* Forces `evidence_status="UNVERIFIED_BLOCKED"`, `deadline="unverified"`, `prize="unknown"`, caps `fit_score <= 45`, and skips LLM calls.
  - *Ollama Offline or Malformed LLM JSON:* Bounded `max_retries=2` Pydantic validation; on failure, logs retry count and falls back cleanly to deterministic 5Q synthesis.

---

## 2. Demo Video Script (2:40 — Strictly ≤ 3:00)

- **0:00 – 0:25 | Hook & Problem:** Show cluttered hackathon/grant tabs. *"Student founders waste hours sifting through duplicate listings, hidden `$0` non-cash rules, and AI tools that hallucinate deadlines on HTTP 403 pages. Opportunity Radar fixes this deterministically for `$0.00`."*
- **0:25 – 0:55 | End-to-End Run (`--demo` & `pytest`):** Run `.venv/bin/pytest -v` (`11 passed`) and `.venv/bin/python run_radar.py --demo` in terminal. Point out: `22 scanned → 1 duplicate collapsed, 2 filtered → 19 actionable (17 ready/conditional + 2 UNVERIFIED_BLOCKED)` and `16/22` projected live Ollama budget at `$0.00`.
- **0:55 – 1:40 | Inside the Report & HTTP 403 Graceful Failure:** Open `dist/demo_report.html` (or GitHub Pages `docs/index.html`).
  - Expand **Before vs. After Time-Saved Formula** (`88m → 22m = 66m saved`, plus 100-item weekly projection).
  - Filter to **Blocked (Manual Check)**: show the Devpost-style `HTTP 403` card tagged `UNVERIFIED_BLOCKED` with `Deadline Unverified`, `Prize Unverified`, and zero fabricated fields.
  - Filter to **$0 / Unverified**: show the `$0 Non-Cash` card and **Devil's Advocate** warning.
- **1:40 – 2:20 | Human Checkpoint Pause (Critical Thinking):** On a student hackathon card, expand **Fine Print Check** (source excerpt) and **5-Question Deep Event Brief**, read **Devil's Advocate**, then click **Override Score** → set a custom score + typed reason, add a **Quick Note**, export an `.ics` deadline, and click **Export decisions.json** to display the human audit log.
- **2:20 – 2:40 | Toggle & Wrap-up:** Click **EN / AR** to show instant RTL accessibility, flash `docs/architecture.svg` + `AI_DISCLOSURE.md`, and close.

---

## 3. Pre-Submit Checklist (Manual Human Steps)

- [ ] **Team Roster (Devpost):** Add all 2–4 student team members before Dec 18, 2026, 5:00 PM Europe/Paris / 6:00 PM Cairo.
- [ ] **Student Enrollment Proof:** Keep valid student enrollment proof ready for every teammate.
- [ ] **Equal Access AI Policy Check:** Verify every `[VERIFY]` box in [AI_DISCLOSURE.md](AI_DISCLOSURE.md) against the Devpost `Overview` tab policy.
- [ ] **Public GitHub + Optional GitHub Pages:** Push `~/opportunity-radar-hetic-2026` to a public GitHub repo; optionally enable GitHub Pages on `main` → `/docs` for 1-click judge testing via `docs/index.html`.
- [ ] **3:2 Thumbnail & Video:** Capture `docs/screenshots/thumbnail-3x2.png` from `dist/demo_report.html` and upload the ≤ 3:00 video.
