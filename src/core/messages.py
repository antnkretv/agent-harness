"""Texts for people from messages.env: refusals, findings and command output."""

import re
from collections.abc import Callable
from functools import cache
from pathlib import Path

_LINE = re.compile(r"^MSG_([a-z][a-z0-9_]*)='([^']*)'$", re.MULTILINE)


def reader(directory: Path) -> Callable[..., str]:
    """Returns msg(key, *values) over messages.env of a directory."""
    @cache
    def texts() -> dict[str, str]:
        return dict(_LINE.findall((directory / "messages.env").read_text(encoding="utf-8")))

    return lambda key, *values: texts()[key] % values


msg = reader(Path(__file__).parent)
"""Returns the text of a key of the core with its values."""
