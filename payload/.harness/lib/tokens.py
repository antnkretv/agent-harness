from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import forge  # noqa: E402
import manifest  # noqa: E402
import tracker  # noqa: E402
from manifest import environ  # noqa: E402
from platform_messages import msg  # noqa: E402


UNSET, UNCHECKED = 2, 3


def checked(name: str) -> tuple[int, str]:
    own = name in forge.token_names
    given = forge.authorized() if own else environ(name)
    if not given and not (own and forge.tokenless):
        return UNSET, msg("token_unset")
    try:
        if own:
            forge.probe()
        else:
            tracker.login()
    except (forge.ForgeError, tracker.TrackerError) as error:
        status = getattr(error, "status", None)
        if not given and status in (401, 403, 404):
            return UNSET, msg("token_unset")
        if status in (401, 403):
            return 1, str(error)
        if status == 404 and own:
            return 1, msg("token_hidden", forge.repo(), forge.rights())
        return UNCHECKED, msg("token_unchecked", error)
    return 0, msg("token_ok")


def rights(name: str) -> str:
    return forge.rights() if name in forge.token_names else tracker.rights()


def main() -> int:
    names = sys.argv[1:]
    if names[:1] == ["--rights"]:
        print(rights(names[1]))
        return 0
    if names[:1] == ["--stdin"]:
        names = names[1:2]
        manifest.GIVEN[names[0]] = sys.stdin.readline().strip()
    worst = 0
    for name in names:
        code, text = checked(name)
        print(f"{name}: {text}")
        worst = max(worst, code)
    return worst


if __name__ == "__main__":
    sys.exit(main())
