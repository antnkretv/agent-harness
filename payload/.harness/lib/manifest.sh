#!/usr/bin/env bash

. "$(dirname "${BASH_SOURCE[0]}")/messages.sh"

# Разбор только в manifest.py: он один дополняет манифест умолчаниями комплекта, второй разборщик ответил бы иначе.
_MANIFEST_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -L)/manifest.py"

_manifest_raw() {
  local out file="${2:-project/manifest.json}" place
  case "$file" in
    project/* | settings.env) place=".harness/$file" ;;
    *) place=".harness/kit/$file" ;;
  esac
  [ -r "$_HARNESS_ROOT/$place" ] || return 1

  out="$(harness_python "$_MANIFEST_PY" get "${2:-project/manifest.json}" "$1" 2>/dev/null | tr -d '\r')" || out=""

  [ -n "$out" ] || return 1
  printf '%s\n' "$out"
}

manifest_get() {
  local out
  out="$(_manifest_raw "$1" "${3:-project/manifest.json}")" && { printf '%s\n' "$out" | head -n1; return 0; }
  printf '%s\n' "${2-}"
}

node_stack() {
  local out
  out="$(harness_python "$(dirname "$_MANIFEST_PY")/node_stack.py" "$1")" || return 1
  printf '%s' "${out//$'\r'/}"
  [ -z "$out" ] || printf '\n'
}

manifest_list() {
  local out
  out="$(_manifest_raw "$1" "${3:-project/manifest.json}")" && { printf '%s\n' "$out"; return 0; }
  # Без кавычек: запасное значение приходит строкой, а отдается списком.
  printf '%s\n' ${2-}
}
