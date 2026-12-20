#!/usr/bin/env bash
# Print a unified diff with colour, so a fix can be reviewed before it is applied.
set -euo pipefail
awk '
  /^(\+\+\+|---)/ { printf "\033[1m%s\033[0m\n", $0; next }
  /^@@/            { printf "\033[36m%s\033[0m\n", $0; next }
  /^\+/            { printf "\033[32m%s\033[0m\n", $0; next }
  /^-/             { printf "\033[31m%s\033[0m\n", $0; next }
                   { print }
' "$1"
