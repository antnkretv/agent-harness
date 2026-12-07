#!/usr/bin/env bash
# Ставит программы гейтов включенных правил: Vale, shellcheck и gitleaks. Скрипт программы лежит в
# слое, только пока включено правило-владелец из kit.json. Один список для всех потребителей:
# снапшот cloud-setup.sh, хук старта удаленной сессии, Check GitHub и CI GitLab.
#
#   ensure-tools.sh [--ci]
#
# Код возврата: 0 - программы на месте; 1 - хотя бы одна не поставлена.
set -euo pipefail

export HARNESS_SAY_PREFIX="tools: "
# shellcheck source=../lib/shell-common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/shell-common.sh"

case "${1:-}" in
  ""|--ci) ;;
  -h|--help) print_header_help "$0"; exit 0 ;;
  *) reject_arg "$1" ;;
esac

scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
status=0

for tool in vale shellcheck gitleaks; do
  [ -f "$scripts/ensure-$tool.sh" ] || continue
  say @tools_installing "$tool"
  bash "$scripts/ensure-$tool.sh" "$@" >/dev/null || { warn @stack_failed "$tool" "ensure-$tool.sh"; status=1; }
done

exit "$status"
