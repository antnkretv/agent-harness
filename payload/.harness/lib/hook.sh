#!/usr/bin/env bash
# Общие функции хуков правки агента: пропуск, блок правки, отказ гейта.

# shellcheck source=messages.sh
. "$(dirname "${BASH_SOURCE[0]}")/messages.sh"

hook_input_file() {
  harness_python -c "
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(3)
value = data.get('tool_input', {}).get('file_path')
sys.stdout.write(str(value or ''))
"
}

hook_skip() {
  warn @hook_skip "$HOOK_NAME" "$(msg "$@")"
  exit 0
}

hook_gate_unusable() {
  warn @hook_gate_unusable "$HOOK_NAME" "$1"
  printf '%s\n' "$2" >&2
  exit 0
}

hook_block() {
  local out="$1"
  shift
  warn "$@"
  printf '\n%s\n' "$out" >&2
  exit 2
}
