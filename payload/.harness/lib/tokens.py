from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import forge  # noqa: E402
import tracker  # noqa: E402
from manifest import environ  # noqa: E402
from platform_messages import msg  # noqa: E402


UNSET, UNCHECKED = 2, 3


def checked(name: str) -> tuple[int, str]:
    if not environ(name):
        return UNSET, msg("token_unset")
    own = name in forge.token_names
    try:
        if own:
            forge.probe()
        else:
            tracker.login()
    except (forge.ForgeError, tracker.TrackerError) as error:
        status = getattr(error, "status", None)
        if status == 401:
            return 1, msg("token_invalid")
        if status in (403, 404):
            return 1, msg("token_forbidden", forge.repo() if own else msg("token_tracker"))
        return UNCHECKED, msg("token_unchecked", error)
    return 0, msg("token_ok")


def main() -> int:
    worst = 0
    for name in sys.argv[1:]:
        code, text = checked(name)
        print(f"{name}: {text}")
        worst = max(worst, code)
    return worst


if __name__ == "__main__":
    sys.exit(main())
