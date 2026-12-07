#!/usr/bin/env bash

# shellcheck source=../messages.env
. "$(dirname "${BASH_SOURCE[0]}")/../messages.env"
# shellcheck source=python.sh
. "$(dirname "${BASH_SOURCE[0]}")/python.sh"
if [ -n "$_HARNESS_ROOT" ] && [ -r "$_HARNESS_ROOT/.harness/project/messages.env" ]; then
  # shellcheck source=/dev/null
  . "$_HARNESS_ROOT/.harness/project/messages.env"
fi

msg() {
  local key="${1#@}" ref
  # ${!ref}, а не declare -n: хуки работают и в bash 3.2 на macOS.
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

say() { [ "${QUIET:-0}" = 1 ] || printf '%s%s\n' "${HARNESS_SAY_PREFIX:-}" "$(msg "$@")"; }
warn() { printf '%s%s\n' "${HARNESS_SAY_PREFIX:-}" "$(msg "$@")" >&2; }
die() { warn "$@"; exit 1; }
usage_die() { warn "$@"; exit 2; }
