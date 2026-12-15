#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=../ci-common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../ci-common.sh"
msg_file="$1"
root="$(harness_project_root)"

if [ "${3-}" != --history ]; then
  agent="$(harness_python "$root/.harness/kit/lib/commit_text.py" coauthor "$msg_file" ${2:+"$2"} 2>/dev/null | tr -d '\r')" || agent=""
  case "$agent" in
    ok) ;;
    "agent "*) die @commit_agent_coauthor "${agent#agent }" ;;
    *) warn @commit_coauthor_unchecked "$agent"; exit 3 ;;
  esac
fi

header="$(grep -vE '^[[:space:]]*#' "$msg_file" | grep -vE '^[[:space:]]*$' | head -n1)" || header=""

fault="$(harness_python "$root/.harness/kit/lib/commit_text.py" header ${2:+"$2"} -- "$header" 2>/dev/null | tr -d '\r')" || fault=""
case "$fault" in
  exempt) printf 'exempt\n'; exit 0 ;;
  format) die @commit_bad_header "${header:-$(msg @value_empty)}" ;;
  "long "*)
    if [ "${2-}" = --stored ]; then
      warn @commit_header_long_stored "${fault#long }"
    else
      die @commit_header_long "${fault#long }"
    fi ;;
  ok) ;;
  *) warn @commit_header_unchecked "$fault"; exit 3 ;;
esac

language="$(harness_python "$root/.harness/kit/lib/commit_text.py" language "$msg_file" ${2:+"$2"} 2>/dev/null | tr -d '\r')" || language=""
case "$language" in
  ok) ;;
  foreign)
    if [ "${3-}" = --history ]; then
      warn @commit_language_history
    else
      die @commit_language
    fi ;;
  *) warn @commit_language_unchecked "$language"; exit 3 ;;
esac

counted="$(harness_python "$root/.harness/kit/lib/commit_text.py" words "$msg_file" ${2:+"$2"} 2>/dev/null | tr -d '\r')" || counted=""
case "$counted" in
  [0-9]*" "[0-9]*) ;;
  *) warn @commit_body_uncounted "$counted"; exit 3 ;;
esac
body_words="${counted%% *}"
body_cap="${counted##* }"
if [ "$body_words" -gt "$body_cap" ]; then
  die @commit_body_long "$body_words" "$body_cap"
fi

exit 0
