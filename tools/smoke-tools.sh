#!/usr/bin/env bash
# Инструменты smoke комплекта, одни для шага CI и для сессии агента: без них kit.py check --adapters
# падает на шагах prose, secret-scan и сборки фикстуры .NET.
#   tools/smoke-tools.sh            # строки export для файла окружения сессии - в stdout
#   tools/smoke-tools.sh --github   # каталоги - в GITHUB_PATH и GITHUB_ENV следующих шагов CI
# Каталог каждого инструмента берется из вывода его скрипта установки: путь к файлу или DOTNET_ROOT=.
set -euo pipefail

github=false
if [ "${1:-}" = --github ]; then
  github=true
  shift
fi
if [ $# -gt 0 ]; then
  printf 'smoke-tools: аргумент "%s" не принят; допустимо: один --github или запуск без аргументов\n' "$1" >&2
  exit 2
fi

kit="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
scripts="$kit/payload/.harness/utils/provisioning/scripts"
dirs=()
add() {
  case " ${dirs[*]} " in *" $1 "*) ;; *) dirs+=("$1") ;; esac
}
binary() {
  local found
  found="$(bash "$scripts/ensure-$1.sh" | tail -n 1)"
  add "$(dirname "$found")"
}

printf 'smoke-tools: проверяю vale, gitleaks и .NET SDK, недостающие поставлю; ход загрузки .NET SDK не выводится\n' >&2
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
