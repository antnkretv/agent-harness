#!/usr/bin/env bash
# Окружение сессии агента: общий тулчейн, затем расширение проекта agents.envScript.
#   session-env.sh --export  напечатать команды export
#
# Отказ расширения называется в stderr: --export печатает общий тулчейн и дает код 1.
set -uo pipefail

SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
case "$SCRIPTS" in
  */.harness/kit/provisioning/scripts) ROOT="${SCRIPTS%/.harness/kit/provisioning/scripts}" ;;
  *) ROOT="$(cd "$SCRIPTS/../../.." && pwd)" ;;
esac
HARNESS_SAY_PREFIX="session-env: "
# shellcheck source=../lib/shell-common.sh
. "$SCRIPTS/../lib/shell-common.sh"
# shellcheck source=../../lib/manifest.sh
. "$ROOT/.harness/kit/lib/manifest.sh"

mode="${1:-}"
case "$mode" in
  -h|--help) print_header_help "$0"; exit 0 ;;
  --export) [ $# -eq 1 ] || reject_arg "$2" ;;
  *) reject_arg "$mode" ;;
esac

base="$(bash "$SCRIPTS/toolchain-env.sh" --export)" || exit 1
eval "$base"

status=0
extra=""
extension="$(manifest_get '.modules.agents.settings.envScript' '')"
if [ -n "$extension" ] && ! extra="$(bash "$ROOT/$extension" --export)"; then
  warn @session_env_extension_failed "$extension"
  extra=""
  status=1
fi
printf '%s\n' "$base"
[ -z "$extra" ] || printf '%s\n' "$extra"
exit "$status"
