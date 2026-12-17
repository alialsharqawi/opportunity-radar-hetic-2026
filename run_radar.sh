#!/usr/bin/env bash
set -euo pipefail

export TZ="${RADAR_TZ:-Africa/Cairo}"
RADAR_DIR="${RADAR_HOME:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
HELPER="$RADAR_DIR/radar_helper.py"
ADAPTER="$RADAR_DIR/llm_adapter.py"
WORK_DIR="$RADAR_DIR/work"
REPORT_DIR="${RADAR_REPORT_DIR:-$RADAR_DIR/dist}"
ARCHIVE_DIR="$RADAR_DIR/archive"
LOG_DIR="$RADAR_DIR/logs"
mkdir -p "$REPORT_DIR" "$ARCHIVE_DIR" "$LOG_DIR" "$WORK_DIR"

PY="$RADAR_DIR/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  PY="$(command -v python3)"
fi

# Safely load RADAR_* / OLLAMA_* defaults from .env without overriding caller environment variables
if [[ -f "$RADAR_DIR/.env" ]]; then
  while IFS= read -r _env_line || [[ -n "$_env_line" ]]; do
    _env_line="${_env_line#"${_env_line%%[![:space:]]*}"}"
    [[ -z "$_env_line" || "$_env_line" == \#* ]] && continue
    if [[ "$_env_line" =~ ^((RADAR|OLLAMA)_[A-Z0-9_]+)=(.*)$ ]]; then
      _env_k="${BASH_REMATCH[1]}"
      _env_v="${BASH_REMATCH[3]}"
      _env_v="${_env_v#"${_env_v%%[![:space:]]*}"}"
      _env_v="${_env_v%"${_env_v##*[![:space:]]}"}"
      if [[ "${#_env_v}" -ge 2 && ( ( "$_env_v" == \"*\" ) || ( "$_env_v" == \'*\' ) ) ]]; then
        _env_v="${_env_v:1:${#_env_v}-2}"
      fi
      if [[ -z "${!_env_k+x}" ]]; then
        export "${_env_k}=${_env_v}"
      fi
    fi
  done < "$RADAR_DIR/.env"
  unset _env_line _env_k _env_v
fi

# Model-agnostic open-weight defaults (Ollama or free-tier OpenAI-compatible)
RADAR_LLM_PROVIDER="${RADAR_LLM_PROVIDER:-ollama}"
RADAR_LLM_MODEL="${RADAR_LLM_MODEL:-qwen2.5:7b}"
RADAR_ENABLE_STAGE2="${RADAR_ENABLE_STAGE2:-0}"
RADAR_WORKERS="${RADAR_WORKERS:-egypt_events egypt_institutions internships hackathons incubators grants}"
RADAR_MAX_PARALLEL="${RADAR_MAX_PARALLEL:-3}"
RADAR_MAX_CANDIDATES_PER_WORKER="${RADAR_MAX_CANDIDATES_PER_WORKER:-50}"

STAMP="$(date '+%Y-%m-%d_%H-%M')"
LOG_FILE="$LOG_DIR/run_${STAMP}.log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "=== Opportunity Radar v6.1 — Run started (${STAMP} ${TZ}) ==="
echo "[config] Python=$PY | provider=${RADAR_LLM_PROVIDER} | model=${RADAR_LLM_MODEL} | stage2=${RADAR_ENABLE_STAGE2} | max_parallel=${RADAR_MAX_PARALLEL}"

# 1. Run deterministic multi-collector pre-step (0 LLM tokens)
echo "[step 1/4] Running deterministic multi-collector pre-step (122 sources)..."
RADAR_WORKERS="$RADAR_WORKERS" RADAR_MAX_CANDIDATES_PER_WORKER="$RADAR_MAX_CANDIDATES_PER_WORKER" "$PY" "$HELPER" pre

rm -f "$WORK_DIR"/worker_*.json "$WORK_DIR"/worker_*.log "$WORK_DIR"/stage2_input.json "$WORK_DIR"/stage2_decisions.json "$WORK_DIR"/stage2.log

read -r -a WORKERS <<< "$RADAR_WORKERS"
echo "[step 2/4] Launching ${#WORKERS[@]} Stage 1 workers via llm_adapter.py (max_parallel=${RADAR_MAX_PARALLEL}: ${WORKERS[*]})..."

run_worker() {
  local name="$1"
  local wlog="$WORK_DIR/worker_${name}.log"
  "$PY" "$ADAPTER" stage1 --worker "$name" > "$wlog" 2>&1
}

declare -A PIDS=()
declare -A ECs=()
MAX_P="${RADAR_MAX_PARALLEL:-3}"
if ! [[ "$MAX_P" =~ ^[1-9][0-9]*$ ]]; then
  MAX_P=3
fi

set +e
for (( i=0; i<${#WORKERS[@]}; i+=MAX_P )); do
  batch=("${WORKERS[@]:i:MAX_P}")
  for w in "${batch[@]}"; do
    run_worker "$w" &
    PIDS["$w"]=$!
    sleep 0.5
  done
  for w in "${batch[@]}"; do
    wait "${PIDS[$w]}"
    ECs["$w"]=$?
  done
done
set -e

MERGE_INPUTS=()
FAILED_WORKERS=()
for w in "${WORKERS[@]}"; do
  f="$WORK_DIR/worker_${w}.json"
  ec="${ECs[$w]:-1}"
  if [[ "$ec" -eq 0 && -s "$f" ]]; then
    MERGE_INPUTS+=("$f")
  else
    FAILED_WORKERS+=("$w")
    if [[ -s "$f" ]]; then
      mv -f "$f" "$WORK_DIR/worker_${w}.partial.json"
    fi
    echo "[warn] Worker ${w} failed (ec=${ec}); quarantined."
  fi
done

if (( ${#MERGE_INPUTS[@]} == 0 )); then
  echo "[error] All ${#WORKERS[@]} workers failed without producing valid JSON." >&2
  exit 1
fi

# 3. Optional Stage 2 Synthesizer
DECISIONS_ARGS=()
if [[ "${RADAR_ENABLE_STAGE2:-0}" == "1" ]]; then
  echo "[step 3/4] Running stage2-prep and Stage 2 Synthesizer..."
  if "$PY" "$HELPER" stage2-prep --input "${MERGE_INPUTS[@]}" --output "$WORK_DIR/stage2_input.json"; then
    if "$PY" "$ADAPTER" stage2 > "$WORK_DIR/stage2.log" 2>&1 && [[ -s "$WORK_DIR/stage2_decisions.json" ]]; then
      DECISIONS_ARGS=(--decisions "$WORK_DIR/stage2_decisions.json")
    else
      echo "[warn] Stage 2 failed; falling back to deterministic merge."
    fi
  fi
else
  echo "[step 3/4] Stage 2 LLM disabled (RADAR_ENABLE_STAGE2=0); proceeding to deterministic merge."
fi

# 4. Deterministic merge + HTML render
echo "[step 4/4] Merging ${#MERGE_INPUTS[@]} worker output(s) and rendering HTML report..."
DIGEST="$RADAR_DIR/prestep_digest.json"
ENRICHED="$RADAR_DIR/enriched_today.json"
REPORT_PATH="$REPORT_DIR/radar_report.html"

MERGE_ARGS=(--input "${MERGE_INPUTS[@]}" --output "$ENRICHED" "${DECISIONS_ARGS[@]}")
if (( ${#FAILED_WORKERS[@]} > 0 )); then
  MERGE_ARGS+=(--keep-missing --failed-workers "${FAILED_WORKERS[@]}")
fi

"$PY" "$HELPER" merge "${MERGE_ARGS[@]}"
"$PY" "$HELPER" render --enriched "$ENRICHED" --digest "$DIGEST" --output "$REPORT_PATH"
echo "=== Opportunity Radar v6.1 — Run finished cleanly -> $REPORT_PATH ==="
