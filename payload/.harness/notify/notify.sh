#!/usr/bin/env bash
set -euo pipefail

SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/messages.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/messages.sh"
# shellcheck source=../lib/forge.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/forge.sh"
case "${1:-}" in -h|--help) printf '%s\n' "$(msg @notify_help)"; exit 0 ;; esac

for name in NOTIFY_KIND NOTIFY_TITLE NOTIFY_BODY; do
  [ -n "${!name:-}" ] || die @notify_need_var "$name"
done
export NOTIFY_KIND NOTIFY_TITLE NOTIFY_BODY

plan=$(harness_python "$SELF/notify.py" channels "$NOTIFY_KIND")
[ -n "$plan" ] || say @notify_no_channels "$NOTIFY_KIND"

failed=0

while read -r channel policy; do
  [ -n "$channel" ] || continue

  adapter="$SELF/channels/${channel}.sh"
  [ -x "$adapter" ] || die @notify_no_adapter "$channel" "$adapter"

  status=0
  "$adapter" </dev/null || status=$?
  case "$status" in
    0) ;;
    3) say @notify_skipped "$NOTIFY_KIND" "$channel" ;;
    *) if [ "$policy" = fatal ]; then
         forge_annotation error "$(msg @notify_failed "$NOTIFY_KIND" "$channel")" >&2
         failed=1
       else
         forge_annotation warning "$(msg @notify_failed "$NOTIFY_KIND" "$channel")" >&2
       fi ;;
  esac
done <<< "$plan"

exit "$failed"
