#!/usr/bin/env bash

harness_project_root() {
  local dir lib
  lib="$(cd "${BASH_SOURCE[0]%/*}" 2>/dev/null && pwd -L)" || lib=""
  case "$lib" in
    */.harness/kit/lib) printf '%s\n' "${lib%/.harness/kit/lib}"; return 0 ;;
  esac
  dir="$PWD"
  while :; do
    if [ -e "$dir/.git" ]; then printf '%s\n' "$dir"; return 0; fi
    [ -n "$dir" ] && [ "$dir" != / ] || break
    dir="${dir%/*}"
  done
  [ -n "${AGENT_PROJECT_DIR:-}" ] || return 1
  printf '%s\n' "$AGENT_PROJECT_DIR"
}

_HARNESS_ROOT="$(harness_project_root)" || _HARNESS_ROOT=""
_HARNESS_MAIN="$(git -C "${_HARNESS_ROOT:-.}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
  && _HARNESS_MAIN="${_HARNESS_MAIN%/*}" || _HARNESS_MAIN="${_HARNESS_ROOT:-.}"

harness_settings() {
  local file line key
  if [ "${CI:-}" != true ] && [ -r "${BASH_SOURCE[0]%/*}/../settings.defaults.env" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
      key="${line%%=*}"
      [[ "$line" == *=* && "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
      unset "$key"
    done <"${BASH_SOURCE[0]%/*}/../settings.defaults.env"
  fi
  for file in "$_HARNESS_MAIN/.harness/settings.env" "${BASH_SOURCE[0]%/*}/../settings.defaults.env"; do
    [ -r "$file" ] || continue
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%$'\r'}"
      key="${line%%=*}"
      [[ "$line" == *=?* && "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
      [ -z "${!key:-}" ] || continue
      export "$key=${line#*=}"
    done <"$file"
  done
}

[ -n "${_HARNESS_SETTINGS:-}" ] || { _HARNESS_SETTINGS=1; harness_settings; }

harness_python() {
  local PYTHONUTF8=1 PYTHONIOENCODING=utf-8
  export PYTHONUTF8 PYTHONIOENCODING
  local runner='command'
  if [ "${1:-}" = --exec ]; then runner='exec'; shift; fi
  case "${OS:-}:${OSTYPE:-}" in
    Windows_NT:*|*:msys*|*:cygwin*)
      if command -v py >/dev/null 2>&1; then "$runner" py -3 "$@"; return $?; fi
      local found
      found=$(type -ap python 2>/dev/null | grep -vi '/WindowsApps/' | head -n 1 || true)
      "$runner" "${found:-python}" "$@" ;;
    *) "$runner" python3 "$@" ;;
  esac
}
