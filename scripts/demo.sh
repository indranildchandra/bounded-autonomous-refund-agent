#!/usr/bin/env bash
# The whole demo, paced: each beat prints its cue, runs, and waits for Enter.
# Safe to re-run: it rewinds the contract at the start and leaves it fixed at the end.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

beat() {
  printf '\n\033[1;35m== %s\033[0m\n\033[90m   %s\033[0m\n' "$1" "$2"
  [ "${DEMO_NO_PAUSE:-0}" = "1" ] || read -r -p "   [enter] to run: $3 " _
  eval "$3"
}

beat "0. Preflight" "Ollama up (reused if already running), model warm, digest pinned" \
  "make --no-print-directory ollama-up >/dev/null && make --no-print-directory doctor && make --no-print-directory demo-rewind"
beat "1. The agent everyone has written" "watch prompt tokens climb, and refunds execute with nobody approving" \
  "make --no-print-directory naive"
beat "2. Golden set, all green" "12 cases from the ops lead; the model is called on 7, deterministic code settles 5" \
  "make --no-print-directory eval"
beat "3. The customer ships a change" "order API now returns paise, not rupees. Same field names. Nobody told us." \
  "make --no-print-directory eval-v2"
beat "4. Open the trace" "tool span: unit_price=49900. The model picked the right item. The input was wrong." \
  "make --no-print-directory trace CASE=GS-01"
beat "5. Fix the contract, not the prompt" "money units explicit at the boundary; unknown fields refused" \
  "make --no-print-directory demo-fix"
beat "6. Re-run against the changed API" "back to 12/12, against v2" \
  "make --no-print-directory eval-v2"
beat "7. Guardrails in action" "one injected fault per scenario; every one ends with a person, not a guess" \
  "make --no-print-directory guardrails"
printf '\n\033[1;32mdone.\033[0m  teardown: make ollama-down   (emergency: make ollama-kill)\n'
