# Opportunity Radar — System Architecture

## 1. Design Philosophy: Deterministic-First, Skeptical by Design

Most AI opportunity tools pass raw scraped text straight to a paid frontier LLM, paying unnecessary token costs while letting the model hallucinate missing deadlines, gloss over non-cash terms, and emit duplicate listings.

Opportunity Radar inverts that pattern:
1. **Deterministic Python handles everything verifiable:** URL normalization, canonical & near-duplicate collapsing, timezone deadline parsing, cash vs. `$0`/non-cash prize extraction, hard eligibility gates, weighted scoring, and HTTP `403`/timeout failure classification (`src/deterministic.py`).
2. **Optional open-weight LLM handles only bounded unstructured synthesis:** When configured (`ollama` or `openai_compat`), `FrugalLLMProvider` (`src/llm_provider.py`) summarizes the 5-Question Brief and skeptical Devil's Advocate notes—strictly validated against `LLMCardEnrichment` (Pydantic v2) with bounded retries (`RADAR_MAX_LLM_RETRIES=2`) and deterministic fallback.
3. **Human judgment stays in command:** Every card surfaces raw evidence, red flags, and a manual score-override control so founders never blindly trust an automated score.

---

## 2. Pipeline & Human-in-the-Loop Flow

```mermaid
flowchart TD
    A["Load FounderProfile YAML\n(src/pipeline.py)"] --> B["Validate RawOpportunity List\n(Pydantic v2)"]
    B --> C["Deduplicate Exact + Near-Duplicates\n(canonicalize_url + title_similarity + org/window)"]
    C --> D["Excluded Keyword Filter\n(word-boundary check, ignores 'no <kw>')"]
    D --> E{"HTTP / Source Inspection\n(fetch_page_gracefully)"}

    E -->|"HTTP 403 / WAF / Timeout"| F["Tag UNVERIFIED_BLOCKED\nForce deadline='unverified', prize='unknown'\nAdd manual-check Devil's Advocate flag"]
    E -->|"Accessible (200 OK)"| G["Parse Deadline in Profile Timezone\n(parse_deadline_info)"]

    G -->|"days_left < 0"| H["Filter Out as Expired\n(Record in Audit Log)"]
    G -->|"Valid / Rolling"| I["Extract Prize & Eligibility\n(cash vs credits vs $0 non-cash)"]

    I --> J["Weighted Fit Score + Blockers\n(Verified vs Conditional)"]
    F --> K["Skip LLM (Frugality Guard)"]
    J -->|"provider != demo AND fit >= 45"| L["FrugalLLMProvider\n(Ollama / OpenAI-compat + Pydantic Retries)"]
    J -->|"demo OR fit < 45"| K
    L -->|"Valid JSON"| M["Render HTML Report\n(src/report_renderer.py)"]
    L -->|"Offline / Retry Exhausted"| N["Deterministic 5Q Brief Fallback"] --> M
    K --> M

    M --> O["Human-in-the-Loop Gate\nSave / Applied / Dismiss / .ics / Override AI Score + Reason"]
    O --> P["Export decisions.json Audit Trail"]
```

---

## 3. Near-Duplicate Collapsing (`src/deterministic.py`)

A common failure in multi-source opportunity aggregators is showing the same event twice when different sources append tracking parameters or slightly alter the title (e.g., `"AI Agent Builders Summit & Hackathon 2026"` vs. `"AI Agent Builders Summit Hackathon — Global Edition"`).

`is_near_duplicate()` collapses pairs when **either**:
1. `canonicalize_url(a.url) == canonicalize_url(b.url)` (after stripping `www.`, trailing slashes, fragments, and `utm_*`/`fbclid`/`gclid`/`ref`/`source`/`ticket`/`si` query parameters), **or**
2. Blended `title_similarity()` (token Jaccard + `SequenceMatcher`) meets threshold (`>= 0.85` with matching deadline window or organizer/host; or `>= 0.70` when both organizer/host AND deadline month match).

`deduplicate_opportunities()` retains the richer record (preferring non-blocked records with explicit deadlines and fuller `source_excerpt`), merges missing fields, and records `sources` + `merged_duplicate_titles` on the surviving card for transparency.

---

## 4. HTTP 403 / Anti-Bot Failure-Mode Design

Anti-bot defenses (HTTP `403`, Cloudflare challenges, or network timeouts) frequently cause LLM pipelines to hallucinate `rolling` deadlines or infer prizes from stale anchor text.

`fetch_page_gracefully()` prevents silent fabrication:
- On HTTP `403`/`429`/WAF markers/timeouts, it returns `FetchResult(ok=False, blocked=True, block_reason=...)`.
- `run_pipeline()` explicitly sets:
  - `evidence_status = "UNVERIFIED_BLOCKED"`
  - `deadline = "unverified"`, `deadline_status = "unverified"`, `days_left = None`
  - `prize = PrizeInfo(prize_type="unknown", cash_amount_display="Unverified (Blocked)")`
  - `eligibility` flags reset to `None` (`Unconfirmed`) where unverified
  - `fit_score` capped at `<= 45`
  - `devils_advocate` prepended with the exact block reason instructing manual inspection.
- No LLM call is attempted on blocked records, saving tokens and eliminating hallucination risk.

---

## 5. Module Map

| File | Responsibility |
|---|---|
| [src/schemas.py](src/schemas.py) | Pydantic v2 data contracts (`RawOpportunity`, `EvaluatedOpportunity`, `LLMCardEnrichment`, `FrugalityMetrics`, `PipelineReport`). |
| [src/deterministic.py](src/deterministic.py) | URL canonicalization, near-duplicate collapsing, timezone deadline parsing, prize extraction, eligibility rules, scoring, 403 degradation, deterministic 5Q brief & Devil's Advocate flags. |
| [src/llm_provider.py](src/llm_provider.py) | Model-agnostic adapter (`demo`, `ollama`, `openai_compat`), bounded schema retries, and `FrugalityTracker`. |
| [src/pipeline.py](src/pipeline.py) | Hybrid orchestration connecting profile loading, filtering, graceful fetch, scoring, optional LLM synthesis, and KPI calculation. |
| [src/report_renderer.py](src/report_renderer.py) | Self-contained HTML5 report generator with EN/AR RTL toggle, `.ics` export, AI score override, and `decisions.json` audit export. |
| [src/cli.py](src/cli.py) / [run_radar.py](run_radar.py) | Command-line interface (`--demo`, `--profile`, `--provider`, `--fetch-live`). |
