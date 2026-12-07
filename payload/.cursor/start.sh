#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
"$(command -v python3 || command -v python)" "$REPO/.harness/ah.py" install >&2

export HARNESS_SAY_PREFIX="start: "
# shellcheck source=../.harness/kit/utils/provisioning/lib/shell-common.sh
. "$REPO/.harness/kit/utils/provisioning/lib/shell-common.sh"

"$REPO/.harness/hooks/python.cmd" "$REPO/.harness/kit/lib/agent_links.py" "$REPO" || true

# Снапшот машины Cursor заморожен на момент сборки, поэтому зависимости ставятся под текущую ветку на каждом старте.
bash "$REPO/.harness/kit/utils/provisioning/scripts/ensure-repo-deps.sh" --repo "$REPO" "$@" \
  || say @cursor_deps_failed >&2
