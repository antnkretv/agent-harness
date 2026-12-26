"""Path globs: * stays inside a directory, ** crosses directories, {a,b} lists variants."""

import re
from collections.abc import Iterable
from functools import lru_cache

from ..lib.refusal import INVALID, Refusal
from ..messages import msg


def problem(masks: Iterable[str]) -> str | None:
    """Returns what is wrong with the first invalid mask."""
    try:
        matching((), masks)
    except Refusal as refusal:
        return str(refusal)
    return None


def matching(files: Iterable[str], masks: Iterable[str]) -> list[str]:
    """Returns files that match any of the masks."""
    patterns = [_compiled(mask) for mask in masks]
    return [file for file in files if any(pattern.fullmatch(file) for pattern in patterns)]


@lru_cache(maxsize=None)
def _compiled(mask: str) -> re.Pattern[str]:
    result = ""
    depth = 0
    for token in re.findall(r"\*\*/|\*\*|\*|\?|\[!?[^\]]+\]|.", mask):
        if token == "**/":
            result += "(?:.*/)?"
        elif token == "**":
            result += ".*"
        elif token == "*":
            result += "[^/]*"
        elif token == "?":
            result += "[^/]"
        elif len(token) > 1:
            result += token.replace("[!", "[^", 1)
        elif token == "{":
            depth += 1
            result += "(?:"
        elif token == "}" and depth:
            depth -= 1
            result += ")"
        elif token == "," and depth:
            result += "|"
        else:
            result += re.escape(token)
    try:
        return re.compile(result)
    except re.error:
        raise Refusal(INVALID, msg("mask_invalid", mask)) from None
