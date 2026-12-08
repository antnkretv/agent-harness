#!/usr/bin/env bash

for _registry in "$(dirname "${BASH_SOURCE[0]}")"/messages.env "$(dirname "${BASH_SOURCE[0]}")"/*/messages.env; do
  # shellcheck source=/dev/null
  . "$_registry"
done

# shellcheck source=../lib/forge.sh
. "$(dirname "${BASH_SOURCE[0]}")/../lib/forge.sh"

annotate() {
  local level="$1"
  shift
  forge_annotation "$level" "$(msg "$@")"
}
