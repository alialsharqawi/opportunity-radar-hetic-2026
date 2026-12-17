# Opportunity Radar v6.1 — 122-Source Hybrid Founder Intelligence Engine

> **HETIC 2026 "AI Agents for Founders Challenge"** submission repository.  
> Ports the full 122-source Opportunity Radar engine (`radar_collectors.py`, `radar_rules.py`, `radar_helper.py`, `radar_store.py`, `radar_render.py`, and 6 Stage 1 + Stage 2 prompts) while replacing proprietary CLI calls with a model-agnostic open-weight `llm_adapter.py` (`$0.00` local Ollama / free-tier OpenAI-compatible).

---

## Zero-Cost Judge Testing (2 Options)

### Option A: 1-Click Static Preview (Sanitized Real Snapshot)
- **Live GitHub Pages Demo:** https://alialsharqawi.github.io/opportunity-radar-hetic-2026/ *(serves `docs/index.html` from `main`)*
- **Local `file://` Preview:** Open [docs/index.html](docs/index.html) or [dist/radar_report.html](dist/radar_report.html) in any browser—renders **162 deduplicated real public opportunities** (`129` ready/conditional + `33` `UNVERIFIED_BLOCKED` HTTP 403 items, `29` near-miss, `218` rejected, `493` raw inbox) with **EN / AR RTL** toggle, **Fine Print Check**, **5-Question Deep Event Brief**, **"Why You Might Skip"** risk note, **Override AI Score + Reason**, `.ics` export, and `decisions.json` audit export.
- **Snapshot Provenance:** The pre-rendered static snapshot (`data/snapshot_enriched.json` + `data/snapshot_digest.json`) captures a **full accumulated multi-source sweep** (`902` total items, not daily volume) exported from an earlier local prototype run (`~/.opportunity_radar` using `agy` / `gemini-4-hydrogen-high`), sanitized of personal/third-party PII, and re-deduplicated/rendered cleanly by the ported open-weight pipeline. Inside this repository, `llm_adapter.py` executes strictly via local open-weight **Ollama** or a **free-tier OpenAI-compatible endpoint** (`$0.00` runtime cost; zero `agy` calls).

### Option B: Run Locally & Verify Tests
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 1. Re-render the sanitized real public snapshot (zero API keys, zero network)
python radar_helper.py render \
  --enriched data/snapshot_enriched.json \
  --digest data/snapshot_digest.json \
  --output dist/radar_report.html

# 2. Run the unit & PII-safety test suite on the real modules
pytest -v
```

### Option C: Full Live Collection + Local Open-Weight Ollama (`$0.00` Runtime)
```bash
# Install Ollama (https://ollama.com) and pull an open-weight model
ollama pull qwen2.5:7b

cp .env.example .env
cp profile.example.json profile.json

# Run deterministic 122-source pre-step (0 LLM tokens) + 6 Stage 1 Ollama workers + merge + render
bash run_radar.sh
```
Or configure a free-tier OpenAI-compatible endpoint in `.env`:
```bash
export RADAR_LLM_PROVIDER=openai_compat
export RADAR_OPENAI_BASE_URL="https://your-free-tier-endpoint.example/v1"
export RADAR_LLM_MODEL="qwen2.5-7b-instruct"
export RADAR_OPENAI_API_KEY="your_token"
python llm_adapter.py stage1 --worker hackathons
```
*(Build environment check: `ollama` is not installed on the build host and `127.0.0.1:11434` is inactive, so no large model weights were downloaded; `llm_adapter.py` includes `estimate_live_llm_budget()` for projected token accounting.)*

---

## Architecture Diagram

![Opportunity Radar Architecture](docs/architecture.png)

- Vector SVG & Mermaid source: [docs/architecture.svg](docs/architecture.svg) · [docs/architecture.mmd](docs/architecture.mmd)
- Detailed technical architecture: [ARCHITECTURE.md](ARCHITECTURE.md)

---

## Real Codebase Inventory

| Component | Role |
|---|---|
| [radar_collectors.py](radar_collectors.py) + [radar_playwright.py](radar_playwright.py) | Deterministic collection across **122 sources** (`17` feeds in [feeds.json](feeds.json), `90` portals in [sources_egypt.json](sources_egypt.json), `12` Telegram channels in [telegram_channels.txt](telegram_channels.txt), `3` APIs: Devpost/GDG/MLH). |
| [radar_rules.py](radar_rules.py) + [rules/verticals.json](rules/verticals.json) | Two-layer regex engine (`global` + `tech`/`business`/`grants`/`internships` overrides) filtering spam, nav noise, and non-actionable news before any LLM call. |
| [radar_helper.py](radar_helper.py) | `pre`, `stage2-prep`, `merge`, `render`, canonical + fuzzy near-duplicate collapsing, `personal_filter()`, `compute_fit_score()`, and `UNVERIFIED_BLOCKED` HTTP 403/timeout degradation. |
| [llm_adapter.py](llm_adapter.py) + [prompts/](prompts/_stage1_base.txt) | Model-agnostic adapter executing the 6 Stage 1 worker prompts (`egypt_events`, `egypt_institutions`, `internships`, `hackathons`, `incubators`, `grants`) + optional Stage 2 synthesizer via Ollama or OpenAI-compatible APIs with Pydantic retries. |
| [radar_store.py](radar_store.py) + [radar_embed.py](radar_embed.py) | Unified storage (`JsonStore` default fallback + optional `PgStore` Postgres/pgvector) and optional multilingual `fastembed`. |
| [radar_render.py](radar_render.py) | Self-contained EN/AR RTL HTML report generator with Time-Saved KPI strip, Fine Print Check, 5Q Deep Event Brief, Why You Might Skip, Score Override, `.ics`, and `decisions.json` export. |
| [run_radar.sh](run_radar.sh) | Portable end-to-end orchestrator (`RADAR_HOME`, `.env`, `pre` → `llm_adapter.py` → `merge` → `render`). |

---

## Screenshots & Real Snapshot Metrics

- **Full Accumulated Sweep Funnel (`data/snapshot_enriched.json` + `data/snapshot_digest.json`, not daily volume):** `902` total items evaluated → `162` actionable cards (`129` ready/conditional + `33` `UNVERIFIED_BLOCKED` HTTP 403 items; `114` dated + `48` rolling; `29` closing ≤ 7d; `10` duplicate pairs collapsed from `172` raw open items including bilingual AR/EN duplicates), `29` near-miss, `218` rejected, `493` raw discovery inbox.
- **Tiered Time-Saved Model (Assumed):** Manual baseline (`191 substantive [162 open + 29 near-miss] × 4.0m + 711 noise triage [218 rejected + 493 inbox] × 0.5m = 1,119.5 min`) vs. Agent + Human Checkpoint (`129 × 1.0m + 33 × 2.5m = 211.5 min`) = **`908.0 min` (`~15.1h`, `81%`)** saved.

### Report Overview (`1200×800`, 3:2 Thumbnail)
![Opportunity Radar Overview](docs/screenshots/thumbnail-3x2.png)

### Human Checkpoint & HTTP 403 Graceful Degradation (`1200×1290`)
![Human Checkpoint and UNVERIFIED_BLOCKED](docs/screenshots/checkpoint_and_blocked.png)
