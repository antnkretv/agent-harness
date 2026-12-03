# shellcheck shell=bash
HARNESS_KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/kit"
export HARNESS_KIT
# shellcheck source=kit/lib/python.sh
. "$HARNESS_KIT/lib/python.sh"
