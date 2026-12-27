"""Texts of people and verbatim quotes of them."""

import re
from collections.abc import Iterable

from core.api.types import TextRef
from engine.api import journal

_MARKER = re.compile(r"^(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")


# Длинный текст журнал отдает ссылкой.
def whole(text: str | TextRef) -> str:
    """Returns a text of a journal event."""
    return text if isinstance(text, str) else journal.text(text)


# Перенос строки и отступ цитату не меняют.
def plain(text: str) -> str:
    """Returns a text without extra spaces and line breaks."""
    return " ".join(text.split())


def quoted(quote: str, text: str) -> bool:
    """Tells whether a text has a quote that is not empty."""
    return bool(plain(quote)) and plain(quote) in plain(text)


# Цитата может кончиться посреди следующей строки, поэтому сверяется весь текст, а называется строка.
def left(text: str, quotes: Iterable[str]) -> list[str]:
    """Returns the lines of a text with words that no quote covers."""
    lines = [plain(line) for line in text.splitlines() if line.strip()]
    whole = open_ = " ".join(lines)
    for quote in filter(None, map(plain, quotes)):
        for found in re.finditer(re.escape(quote), whole):
            open_ = open_[:found.start()] + " " * len(quote) + open_[found.end():]
    missed, start = [], 0
    for line in lines:
        if re.search(r"\w", _MARKER.sub("", open_[start:start + len(line)])):
            missed.append(line)
        start += len(line) + 1
    return missed
