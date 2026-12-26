"""ESLint of an app."""

import json
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from core.api import process
from core.api.types import ApiError, ProcessResult

from ..messages import msg, tail
from ..repo.files import nearest, root

_RULES = Path(__file__).with_name("rules.mjs")


def program(directory: str) -> Path | None:
    """Returns ESLint among the dependencies of an app."""
    found = nearest(directory, "node_modules/eslint/bin/eslint.js")
    return root() / found if found else None


def config(directory: str) -> str | None:
    """Returns the flat config found from a directory up."""
    return nearest(directory, *(f"eslint.config.{suffix}" for suffix in ("js", "mjs", "cjs", "ts", "mts", "cts")))


def run(found: Path, directory: str, *args: str) -> ProcessResult:
    """Runs ESLint in the directory of an app."""
    return process.run(["node", str(found), *args], cwd=str(root() / directory))


# Файлов бывает больше, чем вмещает командная строка. Файл, который конфиг не охватывает, в ответ не попадает.
def rules(found: Path, directory: str, files: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Returns layers and the import rule of each file, given from the directory of the config."""
    with tempfile.TemporaryDirectory() as place:
        names = Path(place) / "files.json"
        names.write_text(json.dumps(list(files)), encoding="utf-8")
        done = process.run(["node", str(_RULES), str(found), str(names)], cwd=str(root() / directory))
    output = done["output"]
    try:
        answer: dict[str, dict[str, Any]] = json.loads(output[output.index("{"):output.rindex("}") + 1])
    except ValueError:
        raise ApiError(msg("node_no_config", directory, tail(output))) from None
    return answer
