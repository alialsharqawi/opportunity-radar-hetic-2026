# AI & Open-Source Disclosure (`AI_DISCLOSURE.md`)

> **Transparency Notice (HETIC 2026 Rules #4 & #7):**  
> This document is synchronized with `SUBMISSION_DRAFT.md` and separates: (1) Runtime AI models, (2) AI-assisted building tools, and (3) Pre-existing open-source libraries. Items marked **`[VERIFY]`** must be confirmed by the human student team against the official Devpost `Overview` tab **Equal Access AI Policy** prior to submission.

---

## 1. Runtime AI Models (Submission Execution)

- **Runtime Cost Budget:** **`$0.00`** (no paid API keys, commercial endpoints, or subscription CLIs are required or used as defaults at runtime).
- **Offline Demo Mode (`--demo`, default quickstart):**
  - Provider/Model: `demo` / `deterministic-demo` (`0` LLM calls, `0` tokens, `0` network requests).
  - All deduplication, timezone parsing, prize classification, eligibility checks, 5Q briefs, and Devil's Advocate flags run deterministically in Python.
- **Primary Live Provider (`--provider ollama`, configured in `.env.example`):**
  - Local open-weight Ollama (`qwen2.5:7b` / `llama3.1` / `mistral` at `http://127.0.0.1:11434`), `$0.00` runtime cost.
- **Optional OpenAI-Compatible Endpoint (`--provider openai_compat`):**
  - User-configured open-weight or free-tier endpoint via `RADAR_OPENAI_BASE_URL` and `RADAR_LLM_MODEL` (no keys or endpoints hardcoded).
- **Environment Availability & Projected Live Token Budget:**
  - Exact check on build machine: **`ollama` is not installed** (`ollama_not_installed`, `http://127.0.0.1:11434` inactive). No large model weights were auto-downloaded.
  - **Projected live Ollama budget on the 22-item demo dataset** (computed by `estimate_live_llm_budget()` in `src/llm_provider.py`): deterministic filtering skips `6/22` items (`1` duplicate, `2` expired/excluded, `2` `UNVERIFIED_BLOCKED`, `1` low-fit `<45`), leaving **`16/22` eligible LLM calls** → projected **`~7,680` prompt + `~3,520` completion tokens** (assumed `~480` prompt / `~220` completion tokens per call) at **`$0.00` local runtime cost**.

---

## 2. AI-Assisted Building Tools (Development & Prototyping)

- **Submission Architecture & Code Generation:**
  - **`Gemini 4 Hydrogen High`** (via Antigravity IDE assistant) was used to help refactor the architecture into `src/`, implement the deterministic pipeline and `FrugalLLMProvider`, upgrade the English/Arabic HTML report UX, write `pytest` tests, and draft documentation.
- **Prior Local Prototype Origin — `[TEAM MUST VERIFY]`:**
  - [ ] `[VERIFY]` The project originated from a separate personal/local prototype (`~/.opportunity_radar`) that invoked the `agy` CLI (`gemini-4-hydrogen-high`) for parallel worker extraction. Confirm that all `agy` invocations and personal data remain completely absent from `~/opportunity-radar-hetic-2026`.
  - [ ] `[VERIFY]` Verify against the exact HETIC 2026 Devpost **Overview** tab **Equal Access AI Policy** whether `Gemini 4 Hydrogen High` (as an IDE coding assistant) and the prior `agy` prototype require any additional form fields on Devpost, and ensure the Devpost `AI Disclosure Statement` matches this file word-for-word.
  - [ ] `[VERIFY]` Confirm all 2–4 student teammates have reviewed and approved this disclosure before final submission.

---

## 3. Pre-Existing Open-Source Libraries (Rule #4)

| Package | License | Role in Submission |
|---|---|---|
| Python 3.10+ Standard Library (`urllib`, `json`, `re`, `html`, `argparse`, `zoneinfo`, `difflib`, `hashlib`) | PSF | Deterministic URL normalization, fuzzy deduplication, HTTP inspection, CLI, and HTML rendering. |
| `pydantic` (`>=2.7,<3.0`) | MIT | Strict schema validation for inputs, pipeline outputs, and bounded LLM JSON retries. |
| `PyYAML` (`>=6.0,<7.0`) | MIT | Loading founder profile and synthetic persona YAML configs. |
| `pytest` (`>=8.0,<10.0`, dev/test only) | MIT | Automated test suite (`tests/`). |
