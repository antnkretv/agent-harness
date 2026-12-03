#!/usr/bin/env bash

. "$(dirname "${BASH_SOURCE[0]}")/messages.sh"

_MANIFEST_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -L)/manifest.py"

_manifest_raw() {
  local out
  [ -r "$_HARNESS_ROOT/.harness/${2:-project/manifest.json}" ] || return 1

  out="$(harness_python "$_MANIFEST_PY" get "${2:-project/manifest.json}" "$1" 2>/dev/null | tr -d '\r')" || out=""

  [ -n "$out" ] || return 1
  printf '%s\n' "$out"
}

manifest_get() {
  local out
  out="$(_manifest_raw "$1" "${3:-project/manifest.json}")" && { printf '%s\n' "$out" | head -n1; return 0; }
  printf '%s\n' "${2-}"
}

manifest_list() {
  local out
  out="$(_manifest_raw "$1" "${3:-project/manifest.json}")" && { printf '%s\n' "$out"; return 0; }
  printf '%s\n' ${2-}
}
