# Opportunity Radar — Frugal, Human-Judgment-First Opportunity Intelligence

> **HETIC 2026 "AI Agents for Founders Challenge"** submission repository.  
> Built to save early-stage founders and student teams manual triage time while enforcing **critical thinking by design**, **graceful failure handling**, and **$0.00 local open-weight runtime frugality**.

---

## Problem Statement

Early-stage founders and student startup teams lose hours every week sifting through scattered hackathons, grants, incubators, and pitch competitions. Naive LLM wrappers create three failure modes:
1. **Duplicate noise:** The same event appears across multiple aggregators with slightly different titles and tracking URLs.
2. **Silent hallucination on blocked pages:** Anti-bot/HTTP `403` portals cause naive agents to guess deadlines, cash prizes, and eligibility.
3. **Unquestioned hype:** Aggregators surface headline prizes while burying `$0` non-cash rules, registered-company gates, or steep effort-to-ROI mismatches.

**Opportunity Radar** uses a **deterministic-first pipeline** for canonicalization, fuzzy near-duplicate collapsing, timezone deadlines, prize classification, hard eligibility rules, and HTTP `403` graceful degradation—invoking a free/local open-weight LLM only where unstructured synthesis is genuinely needed.

---

## Zero-Cost Judge Testing (2 Options)

### Option A: 1-Click Static Preview (GitHub Pages / Local `file://`)
- **Live GitHub Pages Demo:** https://alialsharqawi.github.io/opportunity-radar-hetic-2026/
- **Repository:** https://github.com/alialsharqawi/opportunity-radar-hetic-2026
- Or open [dist/demo_report.html](dist/demo_report.html) / [docs/index.html](docs/index.html) locally in any browser with zero backend required.
- All filters, **EN / AR RTL** toggle, **Quick Notes**, **Override AI Score + Reason**, `.ics` calendar export, and `decisions.json` audit export run 100% client-side.

### Option B: 60-Second Offline CLI Quickstart (`--demo`)
Requires **zero API keys**, **zero external databases**, and **zero network access**:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run the offline demo pipeline against the bundled synthetic dataset
python run_radar.py --demo

# Run the unit & safety test suite (11 tests)
pytest -v
```

Latest `--demo` run output (`22` synthetic listings):
- `Scanned=22 | DuplicatesCollapsed=1 | Filtered=2 | Actionable=19 (17 ready/conditional + 2 UNVERIFIED_BLOCKED for manual check)`
- `Est. Time Saved (Assumed): ~66 min (75%)` — Before (`22 × 4m = 88m`) − After (`17 ready × 1m + 2 blocked × 2.5m = 22m`); illustrative 100-listing week: `~300.5 min (~5.0 hrs)` saved.
- `Projected Live Ollama Budget: 16/22 eligible calls (~7,680 prompt + ~3,520 completion tokens, $0.00 local cost)`.

---

## Plug In Local Ollama or Free-Tier OpenAI-Compatible Endpoint

### 1. Local Open-Weight Ollama (`$0.00` runtime)
```bash
# Install Ollama (https://ollama.com) and pull a small open-weight model
ollama pull qwen2.5:7b

cp .env.example .env
python run_radar.py \
  --input data/demo_opportunities.json \
  --profile config/personas/solo_ai_saas.yaml \
  --provider ollama \
  --model qwen2.5:7b \
  --fetch-live \
  --output dist/report.html
```

### 2. Free-Tier OpenAI-Compatible Endpoint
```bash
export RADAR_LLM_PROVIDER=openai_compat
export RADAR_OPENAI_BASE_URL="https://your-free-tier-endpoint.example/v1"
export RADAR_LLM_MODEL="qwen2.5-7b-instruct"
export RADAR_OPENAI_API_KEY="your_token"
python run_radar.py --input data/demo_opportunities.json --output dist/report.html
```
*(If the endpoint is unreachable or fails Pydantic JSON validation after `RADAR_MAX_LLM_RETRIES=2`, `FrugalLLMProvider` logs the retries and falls back cleanly to deterministic synthesis.)*

---

## Architecture Diagram

![Opportunity Radar Architecture](docs/architecture.png)

- Vector SVG & Mermaid source: [docs/architecture.svg](docs/architecture.svg) · [docs/architecture.mmd](docs/architecture.mmd)
- Detailed technical architecture: [ARCHITECTURE.md](ARCHITECTURE.md)

---

## Competition Rubric Alignment

| Rubric Criterion (Weight) | How Opportunity Radar Addresses It |
|---|---|
| **Business Value & Time Saved (25%)** | Transparent Before vs. After KPI panel showing `22 -> 19 (17 ready/conditional + 2 UNVERIFIED_BLOCKED)` and assumed `66 min (75%)` savings (`~300.5 min` per 100-item week). |
| **Human Judgment by Design (20%) + Critical Thinking Award** | Every card includes **Fine Print Check** + source excerpt, **5-Question Deep Event Brief**, **Devil's Advocate** red flags, and **Human-in-the-Loop Gate** (`Save`/`Applied`/`Dismiss`, `.ics`, Quick Note, **Override AI Score + Reason**, `decisions.json` export). |
| **Agent Design & Reliability (20%)** | Deterministic-first core (`src/deterministic.py`), Pydantic v2 validation (`src/schemas.py`) with bounded retries, and `UNVERIFIED_BLOCKED` degradation on HTTP 403/timeouts. |
| **Frugality & Accessibility (15%)** | Offline `--demo` (`0` LLM calls) + local open-weight Ollama (`$0.00`), plus `ProjectedLLMBudget` telemetry showing `6/22` calls skipped deterministically. |
| **User Experience (10%)** | Self-contained HTML5 report (`dist/demo_report.html` / `docs/index.html`) in English with instant **EN / AR RTL** toggle and zero external CDN dependencies. |
| **Documentation & Responsible AI (10%)** | Synchronized [AI_DISCLOSURE.md](AI_DISCLOSURE.md) + [SUBMISSION_DRAFT.md](SUBMISSION_DRAFT.md) with `[VERIFY]` gates and automated leak tests. |

---

## Screenshots & Honest Limitations

### Report Overview (`1200×800`, 3:2 Thumbnail)
![Opportunity Radar Overview](docs/screenshots/thumbnail-3x2.png)

### Human Checkpoint & HTTP 403 Graceful Degradation
![Human Checkpoint and UNVERIFIED_BLOCKED](docs/screenshots/checkpoint_and_blocked.png)

- All visual assets live under [docs/screenshots/](docs/screenshots/README.md).
- **Bundled data is synthetic:** `data/demo_opportunities.json` contains sanitized synthetic test cases (no personal data, no live scraping during offline `--demo`).
- **Time-saved & projected token numbers are explicit assumptions:** Clearly labeled as formula-driven estimates rather than empirical benchmarks; live Ollama was not executed on this machine because `ollama` is not installed (`ollama_not_installed`).
- **Strict WAF walls remain manual:** HTTP `403`/anti-bot portals are intentionally flagged `UNVERIFIED_BLOCKED` instead of bypassed.
