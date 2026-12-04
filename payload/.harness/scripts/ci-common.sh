#!/usr/bin/env bash

# shellcheck source=messages.env
. "$(dirname "${BASH_SOURCE[0]}")/messages.env"

# shellcheck source=../lib/forge.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/forge.sh"

annotate() {
  local level="$1"
  shift
  forge_annotation "$level" "$(msg "$@")"
}
