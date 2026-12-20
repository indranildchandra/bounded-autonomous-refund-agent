#!/usr/bin/env bash
# Local Ollama lifecycle for the demo. Idempotent and polite:
#   up      start a server ONLY if none is answering, pull the model if missing, warm it
#   status  what is running, what is loaded, does the digest match the pinned one
#   down    unload the demo model; stop the server ONLY if this script started it
#   kill    emergency reset: unload every model and stop every Ollama server process
#
# The model and digest come from the pin in gateway.yaml (LLM_MODEL / LLM_MODEL_DIGEST in .env or the
# environment override it, as in the agent); the endpoint from LLM_BASE_URL, defaulting to :11434.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_DIR="$ROOT/.run"
PID_FILE="$RUN_DIR/ollama.pid"
LOG_FILE="$RUN_DIR/ollama.log"
mkdir -p "$RUN_DIR"

# Read LLM_* from .env without exporting secrets into this shell.
env_value() { [ -f "$ROOT/.env" ] || return 0; sed -n "s/^$1=//p" "$ROOT/.env" | tail -1 | tr -d '"'"'"; }
# The refund-classifier pin, e.g. "model:  ollama/gemma4:e2b@7fbdbf8f5e45" -> gemma4:e2b and 7fbdbf8f5e45.
# Never fatal: 'make ollama-kill' must work even with gateway.yaml missing or edited by hand.
PIN="$(awk '/^refund-classifier:/ {s = 1; next} /^[^[:space:]#]/ {s = 0} s && $1 == "model:" {print $2; exit}' \
  "$ROOT/gateway.yaml" 2>/dev/null | tr -d '"'"'" || true)"
PIN="${PIN#*/}"; PIN_MODEL="${PIN%@*}"; PIN_DIGEST=""; [[ "$PIN" == *@* ]] && PIN_DIGEST="${PIN#*@}"
MODEL="${LLM_MODEL:-$(env_value LLM_MODEL)}"; MODEL="${MODEL:-${PIN_MODEL:-gemma4:e2b}}"
BASE_URL="${LLM_BASE_URL:-$(env_value LLM_BASE_URL)}"; BASE_URL="${BASE_URL:-http://localhost:11434}"
DIGEST="${LLM_MODEL_DIGEST:-$(env_value LLM_MODEL_DIGEST)}"; DIGEST="${DIGEST:-$PIN_DIGEST}"
KEEP_ALIVE="${OLLAMA_KEEP_ALIVE_DEMO:-60m}"
# Every ollama CLI call below (serve, show, ps, stop, pull) targets the configured endpoint.
if [[ "$BASE_URL" != https://* ]]; then export OLLAMA_HOST="${BASE_URL#http://}"; fi

say()  { printf '  %s\n' "$*"; }
ok()   { printf '  \033[32mok\033[0m    %s\n' "$*"; }
warn() { printf '  \033[33mwarn\033[0m  %s\n' "$*"; }
die()  { printf '  \033[31mfail\033[0m  %s\n' "$*"; exit 1; }

is_cloud() { [[ "$BASE_URL" == https://* ]]; }
healthy()  { curl -sf -m 2 "$BASE_URL/api/version" >/dev/null 2>&1; }

cmd_up() {
  if is_cloud; then ok "LLM_BASE_URL is Ollama Cloud ($BASE_URL): nothing to start locally"; return; fi
  command -v ollama >/dev/null || die "ollama not installed. macOS: brew install ollama  (or https://ollama.com/download)"

  if healthy; then
    ok "Ollama already running at $BASE_URL (version $(curl -s "$BASE_URL/api/version" | sed 's/.*"version":"\([^"]*\)".*/\1/')); reusing it, not restarting"
  else
    say "starting 'ollama serve' (log: .run/ollama.log)"
    nohup ollama serve >"$LOG_FILE" 2>&1 &
    echo $! >"$PID_FILE"
    for _ in $(seq 1 30); do healthy && break; sleep 0.5; done
    healthy || die "Ollama did not come up; see .run/ollama.log"
    ok "started Ollama (pid $(cat "$PID_FILE")); 'make ollama-down' will stop it"
  fi

  if ollama show "$MODEL" >/dev/null 2>&1; then
    ok "model $MODEL present"
  else
    say "pulling $MODEL (one time)"
    ollama pull "$MODEL"
  fi

  say "warming $MODEL into memory (keep_alive=$KEEP_ALIVE)"
  curl -sf -m 120 "$BASE_URL/api/generate" -d "{\"model\":\"$MODEL\",\"keep_alive\":\"$KEEP_ALIVE\"}" >/dev/null \
    || die "could not load $MODEL"
  ok "$MODEL loaded and warm"
  cmd_status
}

cmd_status() {
  if is_cloud; then say "gateway: Ollama Cloud ($BASE_URL), model $MODEL"; return; fi
  if ! healthy; then warn "no Ollama answering at $BASE_URL"; return; fi
  local digest
  digest="$(curl -s "$BASE_URL/api/tags" | MODEL="$MODEL" python3 -c 'import json,os,sys; m=os.environ["MODEL"]; print(next((x["digest"][:12] for x in json.load(sys.stdin)["models"] if x["name"] in (m, m+":latest")), ""))')"
  if [ -z "$digest" ]; then warn "$MODEL not pulled"
  elif [[ -z "$DIGEST" ]]; then warn "$MODEL digest $digest; no digest is pinned, so drift cannot be detected"
  elif [[ "$digest" == "$DIGEST"* ]]; then ok "$MODEL digest $digest matches the pinned $DIGEST"
  else warn "$MODEL digest $digest differs from pinned $DIGEST: run the golden set before trusting it"; fi
  say "loaded models:"
  ollama ps | sed 's/^/    /'
  if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    say "server started by this repo: pid $(cat "$PID_FILE")"
  else
    say "server was already running before this repo (left alone by 'make ollama-down')"
  fi
}

cmd_down() {
  if is_cloud; then ok "cloud gateway: nothing to stop locally"; return; fi
  if healthy; then
    ollama stop "$MODEL" >/dev/null 2>&1 && ok "unloaded $MODEL from memory" || say "$MODEL was not loaded"
  fi
  if [ -f "$PID_FILE" ]; then
    local pid; pid="$(cat "$PID_FILE")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" && ok "stopped the Ollama server this repo started (pid $pid)"
    fi
    rm -f "$PID_FILE"
  else
    say "Ollama server was not started by this repo: leaving it running"
  fi
}

cmd_kill() {
  say "emergency reset: unloading all models and stopping every Ollama process"
  if healthy; then
    ollama ps 2>/dev/null | awk 'NR>1 {print $1}' | while read -r m; do ollama stop "$m" >/dev/null 2>&1 && ok "unloaded $m"; done
  fi
  if [ "$(uname)" = "Darwin" ] && pgrep -xq Ollama; then
    osascript -e 'quit app "Ollama"' >/dev/null 2>&1 && ok "quit the Ollama menu-bar app"
  fi
  pkill -f "ollama serve" 2>/dev/null && ok "stopped 'ollama serve'" || true
  pkill -f "ollama runner" 2>/dev/null && ok "stopped model runners" || true
  rm -f "$PID_FILE"
  sleep 1
  healthy && warn "something still answers at $BASE_URL (a service manager may restart it: brew services stop ollama)" \
          || ok "no Ollama answering at $BASE_URL"
}

case "${1:-status}" in
  up) cmd_up ;;
  status) cmd_status ;;
  down) cmd_down ;;
  kill) cmd_kill ;;
  *) echo "usage: $0 {up|status|down|kill}"; exit 2 ;;
esac
