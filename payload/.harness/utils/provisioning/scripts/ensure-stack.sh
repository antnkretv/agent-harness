#!/usr/bin/env bash
# Ставит инструменты стеков приложений манифеста: SDK .NET по global.json решения каждого
# приложения, Node и npm приложений стека node. Один список для всех потребителей: снапшот
# cloud-setup.sh, хук старта удаленной сессии, CI GitLab и apply --stage-gates до гейтов на
# коде проекта. Неудачный инструмент называется в stderr вместе со скриптом повтора.
#
#   ensure-stack.sh
#
# Код возврата: 0 - инструменты на месте; 1 - хотя бы один не поставлен; 3 - у решения .NET нет global.json, а в CI еще и SDK на месте.
set -euo pipefail

export HARNESS_SAY_PREFIX="stack: "
# shellcheck source=../lib/shell-common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/shell-common.sh"
if [ -r "$(dirname "${BASH_SOURCE[0]}")/../lib/dotnet.sh" ]; then
  # shellcheck source=../lib/dotnet.sh
  . "$(dirname "${BASH_SOURCE[0]}")/../lib/dotnet.sh"
fi

case "${1:-}" in
  "") ;;
  -h|--help) print_header_help "$0"; exit 0 ;;
  *) reject_arg "$1" ;;
esac

scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$(harness_project_root)"
status=0

while IFS= read -r solution; do
  [ -n "$solution" ] || continue
  code=0
  bash "$scripts/ensure-dotnet-sdk.sh" --repo "$(dirname "$solution")" || code=$?
  [ "$code" -ne 3 ] || [ -z "${CI:-}" ] || [ -n "$(resolve_dotnet_sdk_root "$(dirname "$solution")" "${DOTNET_INSTALL_DIR:-$HOME/.dotnet}")" ] || code=1
  [ "$code" -ne 3 ] || [ "$status" -ne 0 ] || status=3
  [ "$code" -eq 0 ] || [ "$code" -eq 3 ] || { warn @stack_failed "$(msg stack_dotnet "$solution")" ensure-dotnet-sdk.sh; status=1; }
  [ "$code" -ne 0 ] || dotnet_tools_restore "$(dirname "$solution")" || { warn @stack_failed "$(msg stack_dotnet_tools "$solution")" ensure-stack.sh; status=1; }
done <<<"$(manifest_list '.apps[].solution' '')"

roots="$(node_stack roots)" || { warn @stack_failed "$(msg stack_node)" node_stack.py; roots=""; status=1; }
if [ -n "$roots" ] && [ -f "$scripts/ensure-npm.sh" ]; then
  bash "$scripts/ensure-node.sh" || { warn @stack_failed "$(msg stack_node)" ensure-node.sh; status=1; }
  bash "$scripts/ensure-npm.sh" || { warn @stack_failed "$(msg stack_npm)" ensure-npm.sh; status=1; }
fi

exit "$status"
