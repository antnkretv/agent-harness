"""Texts of the core for people: refusals, findings and command output from messages.env."""

import re
from functools import cache
from pathlib import Path

_LINE = re.compile(r"^MSG_([a-z][a-z0-9_]*)='([^']*)'$", re.MULTILINE)


@cache
def _texts() -> dict[str, str]:
    return dict(_LINE.findall((Path(__file__).parent / "messages.env").read_text(encoding="utf-8")))


def msg(key: str, *values: object) -> str:
    """Returns the text of a key with its values."""
    return _texts()[key] % values
