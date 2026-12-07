#!/usr/bin/env bash

[ -z "${_HARNESS_SHELL_COMMON:-}" ] || return 0
_HARNESS_SHELL_COMMON=1

# Реестр закрыт от shellcheck: время разбора растет квадратично от числа строк.
# shellcheck source=/dev/null
. "$(dirname "${BASH_SOURCE[0]}")/../messages.env"
# shellcheck source=../../../lib/forge.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../lib/forge.sh"

reject_arg() { usage_die @unknown_arg "$1"; }
require_env() { local v; for v; do [ -n "${!v:-}" ] || die @need_var "$v"; done; }
have() { command -v "$1" >/dev/null 2>&1; }
require_command() {
  local command=$1
  shift
  have "$command" && return 0
  [ $# -gt 0 ] || die @no_command "$command"
  die @no_command_for "$command" "$(msg "$@")"
}
require_root() { [ "$(id -u)" -eq 0 ] || die @need_root; }
ci_env() { local pair; for pair; do forge_export_env "$pair" || die @not_in_ci; done; }
ci_path() { forge_add_path "$@"; }
fetch_file() { curl -fsSL --retry 3 --retry-all-errors --retry-max-time 30 --connect-timeout 10 --speed-limit 1 --speed-time 30 "$1" -o "$2"; }

host_arch() {
  case "$(uname -m)" in
    x86_64|amd64) printf amd64 ;;
    aarch64|arm64) printf arm64 ;;
    *) die @tool_unknown_arch "$(uname -m)" ;;
  esac
}

print_header_help() {
  awk 'NR==1 { next }
       /^#/  { sub(/^# ?/, ""); print; next }
       { exit }' "${1:?}"
}
