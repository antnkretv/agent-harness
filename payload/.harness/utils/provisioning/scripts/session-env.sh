#!/usr/bin/env bash
# Окружение сессии агента: общий тулчейн.
#   session-env.sh --export  напечатать команды export
set -euo pipefail

SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export HARNESS_SAY_PREFIX="session-env: "
# shellcheck source=../lib/shell-common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/shell-common.sh"

mode="${1:-}"
case "$mode" in
  -h|--help) print_header_help "$0"; exit 0 ;;
  --export) [ $# -eq 1 ] || reject_arg "$2" ;;
  *) reject_arg "$mode" ;;
esac

exec bash "$SCRIPTS/toolchain-env.sh" --export
