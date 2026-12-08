#!/usr/bin/env bash
set -euo pipefail
[ "$#" = 0 ] && [ "${SSH_ORIGINAL_COMMAND:-}" = diagnostics ] || exit 126
exec /usr/bin/sudo -n "${0%/*}/dispatcher.py"
