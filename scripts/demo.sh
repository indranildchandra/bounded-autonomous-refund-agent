#!/usr/bin/env bash
# Runs the demo steps in order, pausing for Enter before each one (DEMO_NO_PAUSE=1 to skip pauses).
# Safe to re-run: it rewinds the contract at the start and leaves it fixed at the end.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1

step() {
  printf '\n\033[1;35m== %s\033[0m\n\033[90m   %s\033[0m\n' "$1" "$2"
  [ "${DEMO_NO_PAUSE:-0}" = "1" ] || read -r -p "   [enter] to run: $3 " _
  eval "$3"
}

step "1. Preflight" "start Ollama if needed, load the model, check the pinned digest, rewind the contract" \
  "make --no-print-directory ollama-up >/dev/null && make --no-print-directory doctor && make --no-print-directory demo-rewind"
step "2. Unbounded agent" "full history on every call; refunds executed without approval" \
  "make --no-print-directory naive"
step "3. Golden set, order API v1" "12 cases; the model is called on 7, rules settle the other 5" \
  "make --no-print-directory eval"
step "4. Golden set, order API v2" "the order API now returns paise with the same field names" \
  "make --no-print-directory eval-v2"
step "5. Trace of GS-01" "tool span shows unit_price=49900; model span shows the correct classification" \
  "make --no-print-directory trace CASE=GS-01"
step "6. Contract fix" "explicit money unit at the tool boundary; unknown fields rejected" \
  "make --no-print-directory demo-fix"
step "7. Golden set, order API v2, after the fix" "expected: 12/12" \
  "make --no-print-directory eval-v2"
step "8. Guardrails" "one injected fault per scenario" \
  "make --no-print-directory guardrails"
printf '\n\033[1;32mdone.\033[0m  teardown: make ollama-down   (if something is stuck: make ollama-kill)\n'
