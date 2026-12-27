"""Vale rule built from the term table of the project."""

import json
import re

from core.api.types import ApiError

from ..messages import msg

_CELL = re.compile(r"(?<!\\)\|")
_PATTERN = re.compile(r"`([^`]+)`")


def rule(file: str, text: str) -> str:
    """Returns a substitution rule: patterns of the column with checks turn into the term of their row."""
    names = msg("vale_glossary_column_term"), msg("vale_glossary_column_check")
    swaps: dict[str, str] = {}
    columns: tuple[int, ...] | None = None
    for line in text.splitlines():
        if not line.startswith("|"):
            columns = None
            continue
        cells = [cell.strip().replace("\\|", "|") for cell in _CELL.split(line.strip())[1:-1]]
        if columns is None:
            columns = tuple(cells.index(name) for name in names) if set(names) <= set(cells) else ()
        elif columns and max(columns) < len(cells):
            term, check = columns
            swaps |= dict.fromkeys(_PATTERN.findall(cells[check]), cells[term])
    if not swaps:
        raise ApiError(msg("vale_glossary_empty", file, *names))
    # JSON - годный YAML.
    return json.dumps({"extends": "substitution", "message": msg("vale_glossary_term", "%s", "%s"), "level": "warning",
                       "scope": "text", "ignorecase": True, "nonword": True, "swap": swaps}, ensure_ascii=False)
