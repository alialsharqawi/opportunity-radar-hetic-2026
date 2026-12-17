# Opportunity Radar — System Architecture (`v6.1`)

## 1. Hybrid "Collect Broad, Filter Narrow" Design

Opportunity Radar separates **mechanical high-volume collection & hygiene** (pure Python, `0` LLM tokens) from **bounded unstructured reasoning** (6 specialized Stage 1 workers + optional Stage 2 synthesizer via `llm_adapter.py`):

1. **Deterministic Pre-Step (`radar_helper.py pre`):**
   - `radar_collectors.py` + `radar_rules.py` gather from **122 verified sources** (`17` RSS/Google Alerts in `feeds.json`, `90` portals in `sources_egypt.json` with HTTP + optional Playwright, `12` `t.me/s/` channels in `telegram_channels.txt`, and `3` APIs: Devpost, GDG, MLH).
   - Strips navigation noise (`is_portal_noise_url()`), applies vertical regex rules (`rules/verticals.json`), checks link health (`check_opportunity_link()`), pre-fetches up to `4,500` chars (`page_excerpt`), and shards bounded slices into `work/slice_<worker>.json`.
2. **Stage 1 Workers (`llm_adapter.py stage1`):**
   - Executes the 6 specialized prompts (`prompts/_stage1_base.txt` + `prompts/workers/{egypt_events,egypt_institutions,internships,hackathons,incubators,grants}.txt`) against **local open-weight Ollama** (`$0.00`) or an optional free-tier OpenAI-compatible endpoint.
   - Enforces strict Pydantic v2 output validation (`Stage1WorkerOutput`) with bounded retries (`RADAR_MAX_LLM_RETRIES=2`) and quarantines failed/partial workers without dropping existing records.
3. **Optional Stage 2 & Deterministic Merge (`radar_helper.py merge`):**
   - When `RADAR_ENABLE_STAGE2=1`, `stage2-prep` + `llm_adapter.py stage2` adjudicate `fastembed` similarity clusters and `needs_review` items; when `0` (default), `cmd_merge()` runs purely deterministic deduplication and `personal_filter()`.
4. **Storage & Human-in-the-Loop UI (`radar_store.py` + `radar_render.py`):**
   - `JsonStore` (`history.json`, stdlib-only default) or optional `PgStore` (Postgres + pgvector).
   - `radar_render.py` renders an English-default (with **EN / AR RTL** toggle) interactive report with Time-Saved funnel KPIs, Fine Print Check, 5-Question Deep Event Brief, **"Why You Might Skip"** risk callouts, **Override AI Score + Reason**, `.ics` calendar downloads, and `decisions.json` audit export.

---

## 2. Near-Duplicate Collapsing (`radar_helper.py`)

`_dedup_incoming_by_canonical_url()` and `cmd_merge()` combine:
- `canonicalize_url()` (strips `utm_*`, `fbclid`, `gclid`, `ticket`, `ref`, `source`, `si`, `www.`, and trailing slashes).
- `_is_near_duplicate_opp()`: computes blended token-Jaccard + `SequenceMatcher` similarity (`_title_similarity()`), parenthetical-stripped normalized title similarity (`_strip_title_parenthetical()`), matching organizer/host (`_norm_org_key()` + cross-lingual `_org_anchor_tokens()` matching bilingual AR/EN organizer variants such as `GDG on Campus — ... (AAST أبو قير)` vs. `GDG on Campus AAST Abu Qir`), and deadline month (`_deadline_month()`).
- On match, `_merge_duplicate_items()` keeps the richer record, preserves `sources`, `merged_duplicate_titles`, and `merged_duplicate_urls` for card transparency, and keeps the earlier valid deadline. On the real 172-item open sweep, this collapsed **10 duplicate pairs** (`172 → 162`).

---

## 3. Graceful HTTP 403 / WAF / Timeout Degradation

- `check_opportunity_link()` and `prefetch_candidate_page_status()` classify HTTP `401`/`403`/`429`, WAF markers (`PREFETCH_BLOCK_MARKERS`), and timeouts as `blocked=True` with explicit `block_reason` instead of returning a silent empty string.
- In `cmd_merge()` and `radar_render.py` (`_infer_evidence_status()`), any entry with `link_check.http_status in {401, 403, 429}`, `blocked=True`, or `evidence_status="UNVERIFIED_BLOCKED"` is tagged **`Blocked · Manual Check`**, never defaults missing deadlines to `rolling`, and displays a prominent **"Why You Might Skip"** warning instructing the human to verify rules manually.
- In the real sanitized snapshot (`data/snapshot_enriched.json`), **`33` Devpost/portal entries** with `http_status: 403` are cleanly surfaced with this `UNVERIFIED_BLOCKED` checkpoint.
