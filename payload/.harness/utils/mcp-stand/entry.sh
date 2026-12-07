#!/usr/bin/env bash
# Принудительная команда ключа SSH стенда: пускает только diagnostics в диспетчер.
set -euo pipefail
[ "$#" = 0 ] && [ "${SSH_ORIGINAL_COMMAND:-}" = diagnostics ] || exit 126
exec /usr/bin/sudo -n "${0%/*}/dispatcher.py"
