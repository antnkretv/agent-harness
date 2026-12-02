#!/usr/bin/env bash

# shellcheck source=../messages.env
. "$(dirname "${BASH_SOURCE[0]}")/../messages.env"
# shellcheck source=python.sh
. "$(dirname "${BASH_SOURCE[0]}")/python.sh"
_HARNESS_ROOT="$(harness_project_root)" || _HARNESS_ROOT=""
if [ -n "$_HARNESS_ROOT" ] && [ -r "$_HARNESS_ROOT/.harness/project/messages.env" ]; then
  # shellcheck source=/dev/null
  . "$_HARNESS_ROOT/.harness/project/messages.env"
fi

platform_msg() {
  local key="${1#@}" ref
  ref="MSG_$key"
  shift
  if [ -z "${!ref+set}" ]; then
    printf '@%s' "$key"
    [ $# -eq 0 ] || printf ' %s' "$@"
    return 0
  fi
  # shellcheck disable=SC2059
  printf -- "${!ref}" "$@"
}

platform_say() { printf '%s%s\n' "${PLATFORM_SAY_PREFIX:-}" "$(platform_msg "$@")"; }
platform_warn() { printf '%s\n' "$(platform_msg "$@")" >&2; }
platform_die() { platform_warn "$@"; exit 1; }
