#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=../ci-common.sh
. "$(dirname "${BASH_SOURCE[0]}")/../ci-common.sh"
case "${1:-}" in -h|--help) printf '%s\n' "$(msg @shell_check_help)"; exit 0 ;; esac
REPO_ROOT="$(harness_project_root)"

[ $# -gt 0 ] || { say @shell_check_nothing; exit 0; }

say @shell_check_count "$#"

status=0
for script in "$@"; do
  "$BASH" -n "$script" || status=1
done

if ! sc="$("$REPO_ROOT/.harness/kit/utils/provisioning/scripts/ensure-shellcheck.sh" | tail -1)"; then
  annotate error @shell_check_no_shellcheck
  [ "$status" -eq 0 ] || exit "$status"
  exit 3
fi

printf 'shellcheck %s\n' "$("$sc" --version | sed -n 's/^version: //p')"

# Голое "! cmd" под set -e статус не проверяет, а SC2251 уровня info ниже порога warning.
LC_ALL=C.UTF-8 "$sc" -x -P SCRIPTDIR -S info --include=SC2251 -f gcc "$@" || status=1
LC_ALL=C.UTF-8 "$sc" -x -P SCRIPTDIR -S warning -e SC1090,SC2153 -f gcc "$@" || status=1

exit "$status"
