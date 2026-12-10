#!/usr/bin/env bash
set -euo pipefail

name="${AGENT_HARNESS_NAME:-__NAME__}"
version="${AGENT_HARNESS_VERSION:-__VERSION__}"
repository="${AGENT_HARNESS_REPOSITORY:-__REPOSITORY__}"
url="$repository/releases/download/v$version/$name-$version.tar.gz"

fail() {
  printf 'agent-harness: %s\n' "$1" >&2
  exit 1
}

case "${OS:-}:${OSTYPE:-}" in
  Windows_NT:*|*:msys*|*:cygwin*)
    fail "на Windows вопросы установки идут в PowerShell: irm $repository/releases/latest/download/install.ps1 | iex" ;;
esac

root="$(git rev-parse --show-toplevel 2>/dev/null)" || fail "запустите команду в рабочей копии git-репозитория проекта"
{ [ -t 1 ] && : </dev/tty; } 2>/dev/null || fail "вопросы установки задаются только в терминале: запустите команду в терминале"

fetch() {
  curl -fsSL --connect-timeout 30 --retry 3 --speed-limit 1024 --speed-time 60 -o "$2" "$1" || fail "не удалось скачать $1"
}

digest() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d ' ' -f 1
}

cache="$HOME/.cache/$name-$version"
archive="$cache/$name-$version.tar.gz"
mkdir -p "$cache"
if ! { [ -f "$archive" ] && [ -f "$archive.sha256" ] && [ "$(cut -d ' ' -f 1 <"$archive.sha256")" = "$(digest "$archive")" ]; }; then
  rm -f "$archive" "$archive.sha256"
  fetch "$url" "$archive.part"
  fetch "$url.sha256" "$archive.sha256.part"
  expected="$(cut -d ' ' -f 1 <"$archive.sha256.part")"
  actual="$(digest "$archive.part")"
  [ "$expected" = "$actual" ] || { rm -f "$archive.part" "$archive.sha256.part"; fail "sha256 архива $actual не совпал с опубликованным $expected"; }
  mv "$archive.sha256.part" "$archive.sha256"
  mv "$archive.part" "$archive"
fi
rm -rf "$cache/source"
mkdir "$cache/source"
tar -xzf "$archive" -C "$cache/source"
kit="$(find "$cache/source" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
[ -f "$kit/installer/ah.py" ] || fail "в архиве нет каталога комплекта с installer/ah.py"

python=(bash "$kit/payload/.harness/hooks/python.cmd")
"${python[@]}" -c 'import sys; sys.exit(sys.version_info < (3, 11, 4))' 2>/dev/null \
  || fail "нужен Python 3.11.4 или новее: интерпретатор, который выбирает .harness/hooks/python.cmd, не найден или старше"

init=("${python[@]}" -B "$kit/installer/ah.py" init --target "$root" --archive "$archive")
AGENT_HARNESS_ENTRY=release "${init[@]}" </dev/tty || {
  code=$?
  printf 'agent-harness: ah init завершился с кодом %s; повтор из кеша:\nAGENT_HARNESS_ENTRY=release' "$code" >&2
  printf ' %q' "${init[@]}" >&2
  printf ' </dev/tty\n' >&2
  exit "$code"
}
