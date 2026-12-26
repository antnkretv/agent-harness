#!/bin/sh
# Forced command of the SSH key: hands a request over to the dispatcher and runs nothing else.
set -eu
case "${SSH_ORIGINAL_COMMAND:-}" in
  "diagnostics "*) ;;
  *) exit 126 ;;
esac
printf '%s' "${SSH_ORIGINAL_COMMAND#diagnostics }" | sudo -n "${0%/*}/dispatcher.py"
