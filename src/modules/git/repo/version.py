"""Version in a file: a dotted path in JSON or a regular expression with one group."""

import json
import re
from typing import Any

from core.api.types import ApiError

from ..messages import msg

_MARK = "\ufffc"


def replaced(text: str, file: str, field: str, version: str) -> str:
    """Returns the text of a file with another version."""
    start, end = _place(text, file, field)
    return text[:start] + version + text[end:]


def _place(text: str, file: str, field: str) -> tuple[int, int]:
    if not file.endswith(".json"):
        found = re.search(field, text, re.MULTILINE)
        if found and found.re.groups == 1:
            return found.span(1)
        raise ApiError(msg("version_unmatched", file, field))
    # Такой же ключ бывает и в другом месте файла: нужный узнают разбором текста с меткой вместо значения.
    keys = field.split(".")
    for found in re.finditer(rf'"{re.escape(keys[-1])}"\s*:\s*"([^"]*)"', text):
        start, end = found.span(1)
        if _at(json.loads(text[:start] + _MARK + text[end:]), keys) == _MARK:
            return start, end
    raise ApiError(msg("version_absent", file, field))


def _at(data: Any, keys: list[str]) -> Any:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None
    return data
