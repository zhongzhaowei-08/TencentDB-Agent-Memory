#!/usr/bin/env bash
# Start the standalone MemoryCore Gateway for the experiments.
#
#   MODE=bm25|hybrid|fast ./start_gateway.sh
#
# Required env (never written to disk):
#   TDAI_LLM_API_KEY   OpenAI-compatible API key
#   TDAI_LLM_BASE_URL  e.g. https://api.openai.com/v1
#   TDAI_LLM_MODEL     e.g. gpt-4o-mini
# Optional:
#   TDAI_DATA_DIR      data directory (default ~/.memory-tencentdb/memory-tdai)
#   TDAI_GATEWAY_PORT  default 8420
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE="$HERE/../../MemoryCore"
MODE="${MODE:-bm25}"
PORT="${TDAI_GATEWAY_PORT:-8420}"
LOG="${GATEWAY_LOG:-/tmp/tdb_gateway_${MODE}.log}"

case "$MODE" in
  bm25)   CFG="$HERE/tdai-gateway.bm25.yaml" ;;
  hybrid) CFG="$HERE/tdai-gateway.hybrid.yaml" ;;
  fast)   CFG="$HERE/tdai-gateway.fast.yaml" ;;
  *) echo "MODE must be bm25, hybrid or fast" >&2; exit 2 ;;
esac

: "${TDAI_LLM_API_KEY:?set TDAI_LLM_API_KEY}"
: "${TDAI_LLM_BASE_URL:?set TDAI_LLM_BASE_URL}"
: "${TDAI_LLM_MODEL:?set TDAI_LLM_MODEL}"

export TDAI_GATEWAY_CONFIG="$CFG"
export TDAI_GATEWAY_HOST="127.0.0.1"
export TDAI_GATEWAY_PORT="$PORT"
export TDAI_INSTANCE_ID="${TDAI_INSTANCE_ID:-exp}"
# Standalone mode keeps pipeline state in-process, so a fresh data dir per run is
# the simplest way to get a clean slate.
export TDAI_DATA_DIR="${TDAI_DATA_DIR:-$HOME/.memory-tencentdb/exp-${MODE}}"

cd "$CORE"
echo "config=$CFG" > "$LOG"
echo "data=$TDAI_DATA_DIR port=$PORT model=$TDAI_LLM_MODEL" >> "$LOG"
exec node --import tsx src/gateway/server.ts >> "$LOG" 2>&1
