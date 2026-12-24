#!/usr/bin/env bash
# Ставит инструменты smoke комплекта: Vale, gitleaks и .NET SDK для фикстуры tools/fixtures/dotnet.
# Без них kit.py check --adapters падает на шагах prose, secret-scan и сборки фикстуры .NET.
#   eval "$(bash tools/smoke-tools.sh)"   # поставить и подключить в текущей оболочке: в stdout идут строки export
#   bash tools/smoke-tools.sh --github    # поставить в CI: каталоги - в GITHUB_PATH и GITHUB_ENV следующих шагов
#   bash tools/smoke-tools.sh --help      # показать эту справку, ничего не устанавливая
set -euo pipefail

kit="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
provisioning="$kit/payload/.harness/utils/provisioning"
github=false
case "${1:-}" in
  --github) github=true; shift ;;
  --help)
    # shellcheck source=../payload/.harness/utils/provisioning/lib/shell-common.sh
    . "$provisioning/lib/shell-common.sh"
    print_header_help "${BASH_SOURCE[0]}"
    exit 0
    ;;
esac
if [ $# -gt 0 ]; then
  printf 'smoke-tools: аргумент "%s" не принят; допустимо: --github, --help или запуск без аргументов\n' "$1" >&2
  exit 2
fi

scripts="$provisioning/scripts"
dirs=()
add() {
  case " ${dirs[*]} " in *" $1 "*) ;; *) dirs+=("$1") ;; esac
}
# Путь к файлу инструмента - последняя строка вывода его скрипта установки.
binary() {
  local found
  found="$(bash "$scripts/ensure-$1.sh" | tail -n 1)"
  add "$(dirname "$found")"
}

binary vale
binary gitleaks
dotnet="$(bash "$scripts/ensure-dotnet-sdk.sh" --repo "$kit/tools/fixtures/dotnet/src" --no-runtimes | tail -n 1)"
dotnet="${dotnet#DOTNET_ROOT=}"
add "$dotnet"

if "$github"; then
  printf '%s\n' "${dirs[@]}" >> "$GITHUB_PATH"
  echo "DOTNET_ROOT=$dotnet" >> "$GITHUB_ENV"
else
  path="$(IFS=:; echo "${dirs[*]}")"
  printf "export PATH=\"%s:\$PATH\"\nexport DOTNET_ROOT=\"%s\"\n" "$path" "$dotnet"
fi
