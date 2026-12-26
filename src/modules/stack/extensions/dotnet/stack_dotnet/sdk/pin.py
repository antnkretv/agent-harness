"""Version of the .NET SDK in global.json."""

import json
import re

from ..repo.files import nearest, text

_EXACT = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?")


# Версия пустая, если файла нет, он не читается или версия в нем не точная.
def pin(directory: str) -> tuple[str | None, str]:
    """Returns global.json of a directory and the exact version in it."""
    file = nearest(directory, "global.json")
    if file is None:
        return None, ""
    try:
        version = str(json.loads(text(file))["sdk"]["version"])
    except (ValueError, KeyError, TypeError):
        return file, ""
    return file, version if _EXACT.fullmatch(version) else ""
