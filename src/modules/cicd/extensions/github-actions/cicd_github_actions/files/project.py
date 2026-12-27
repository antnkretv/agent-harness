"""Files of the project and templates of the kit."""

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from core.api import context, process
from core.api.types import ApiError

MASKS = (".github/workflows/*.yml", ".github/workflows/*.yaml")
CHECK_FILE = ".github/workflows/ah-check.yml"

_HOLE = re.compile(r"\{\{([\w#/:-]+)\}\}")
_PINS = {
    "sha:actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",         # v7.0.1
    "sha:actions/upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",  # v7.0.2
    "sha:astral-sh/setup-uv": "c771a70e6277c0a99b617c7a806ffedaca235ff9",       # v9.0.0
}


def root() -> Path:
    """Returns the root of the working copy."""
    done = process.run(["git", "rev-parse", "--show-toplevel"])
    if done["exitCode"]:
        raise ApiError(done["output"].strip())
    return Path(done["output"].strip())


def checked() -> bool:
    """Tells whether a workflow of the project runs ah cicd check."""
    return any(re.search(r"^[^#\n]*\bah cicd check\b", text, re.MULTILINE) for text in texts(context.files(MASKS)).values())


# Удаленный файл git еще называет.
def texts(files: Iterable[str]) -> dict[str, str]:
    """Returns the content of files by path."""
    top = root()
    return {file: (top / file).read_text(encoding="utf-8") for file in files if (top / file).is_file()}


def template(path: str) -> str:
    """Returns a template of the kit without notes for its authors."""
    text = (Path(__file__).parents[2] / path).read_text(encoding="utf-8")
    return "".join(line for line in text.splitlines(keepends=True) if not line.startswith("#: ") or _HOLE.fullmatch(line[3:].strip()))


def check_step() -> str:
    """Returns the step a workflow of the project lacks."""
    return filled(template("snippets/ah-check-step.yml"), {})


# Строка, у которой значения нет, в файл не идет.
def filled(text: str, values: Mapping[str, Any]) -> str:
    """Returns a template with its values as YAML."""
    known = {**_PINS, **values}
    lines = []
    for line in text.splitlines(keepends=True):
        names = _HOLE.findall(line)
        if any(known[name] is None for name in names):
            continue
        depth = len(line) - len(line.lstrip())
        lines.append(_HOLE.sub(lambda hole: _block(known[hole[1]], depth + 2), line))
    return re.sub(r" +$", "", "".join(lines), flags=re.MULTILINE)


def _block(value: Any, depth: int) -> str:
    """Returns a value as YAML that stands after a key."""
    if isinstance(value, str):
        return value
    if not isinstance(value, dict) or not value:
        return json.dumps(value, ensure_ascii=False)
    return "".join(f"\n{' ' * depth}{name}: {_block(item, depth + 2) if isinstance(item, dict) else json.dumps(item, ensure_ascii=False)}"
                   for name, item in value.items())
