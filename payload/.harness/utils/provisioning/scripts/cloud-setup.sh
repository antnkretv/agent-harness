#!/usr/bin/env bash
# Setup script окружения облачного агента: ставит toolchain в снапшот окружения.
# Набор шагов задает манифест .harness/project/manifest.json.
set -euo pipefail

export HARNESS_SAY_PREFIX="web-setup: "
# shellcheck source=../lib/shell-common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/shell-common.sh"

case "${1:-}" in
  -h|--help) print_header_help "$0"; exit 0 ;;
esac

REPO_ROOT="$(harness_project_root)"
cd "$REPO_ROOT" || { warn @cd_failed "$REPO_ROOT"; exit 1; }
say @web_setup_repo "$REPO_ROOT"

scripts=.harness/kit/utils/provisioning/scripts
solutions="$(manifest_list '.apps[].solution' '')"
steps="$(manifest_list '.setup.snapshot' '')"

failed=0

say @web_setup_vale
"$scripts/ensure-vale.sh" >/dev/null || { warn @check_failed ensure-vale.sh; failed=1; }
say @web_setup_shellcheck
"$scripts/ensure-shellcheck.sh" >/dev/null || { warn @check_failed ensure-shellcheck.sh; failed=1; }
say @web_setup_gitleaks
"$scripts/ensure-gitleaks.sh" >/dev/null || { warn @check_failed ensure-gitleaks.sh; failed=1; }

if [ -n "$solutions" ] && [ -x "$scripts/ensure-dotnet-sdk.sh" ]; then
  say @web_setup_dotnet
  while IFS= read -r solution; do
    "$scripts/ensure-dotnet-sdk.sh" --repo "$(dirname "$solution")" || { warn @check_failed ensure-dotnet-sdk.sh; failed=1; }
  done <<< "$solutions"
  say @web_setup_pwsh
  "$scripts/ensure-pwsh.sh" >/dev/null || warn @web_setup_optional_failed ensure-pwsh.sh
fi

if [ -f .node-version ] && [ -x "$scripts/ensure-node.sh" ]; then
  say @web_setup_node
  "$scripts/ensure-node.sh" || { warn @check_failed ensure-node.sh; failed=1; }
  say @web_setup_npm
  "$scripts/ensure-npm.sh" || { warn @check_failed ensure-npm.sh; failed=1; }
fi

if [ -x "$scripts/ensure-lsp.sh" ]; then
  say @web_setup_lsp
  "$scripts/ensure-lsp.sh" || warn @web_setup_optional_failed ensure-lsp.sh
fi

"$scripts/ensure-toolchain-profile.sh" || { warn @check_failed ensure-toolchain-profile.sh; failed=1; }

while IFS= read -r step; do
  [ -n "$step" ] || continue
  say @web_setup_step "$step"
  bash -c "$step" </dev/null || { warn @check_failed "$step"; failed=1; }
done <<<"$steps"

if [ "$failed" = "1" ]; then
  warn @web_setup_partial
fi

exit "$failed"
