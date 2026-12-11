#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "lib"))
import agent_hook  # noqa: E402
from platform_messages import msg  # noqa: E402
from text_gate import evaluate  # noqa: E402


def main() -> int:
    try:
        payload = json.load(sys.stdin.buffer)
    except (json.JSONDecodeError, ValueError):
        return 0

    try:
        reason = evaluate(payload)
    except Exception as error:
        reason = msg("textlint_fault", f"{type(error).__name__}: {error}")
    if reason:
        agent = sys.argv[1] if len(sys.argv) > 1 else ""
        print(json.dumps(agent_hook.hooked(agent).reply("tool", reason) if agent else {"deny": True, "reason": reason}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
