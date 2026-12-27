"""Files of the project and templates of the kit."""

import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from core.api import config, context, process
from core.api.types import ApiError

FILE = ".gitlab-ci.yml"
MASKS = (FILE, ".gitlab/ci/**/*.yml", ".gitlab/ci/**/*.yaml")

_HOLE = re.compile(r"\{\{([\w#/:-]+)\}\}")


def root() -> Path:
    """Returns the root of the working copy."""
    return _git("--show-toplevel")


def main_clone() -> Path:
    """Returns the clone the config of the project is read from."""
    common = _git("--git-common-dir")
    return common.parent if common.name == ".git" else root()


def checked() -> bool:
    """Tells whether a job of the project runs ah cicd check."""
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


def check_job() -> str:
    """Returns the job the project lacks."""
    return filled(template("snippets/ah-check-step.yml"), {"image": config.settings("cicd.gitlab-ci")["image"]})


# Строка, у которой значения нет, в файл не идет.
def filled(text: str, values: Mapping[str, Any]) -> str:
    """Returns a template with its values as YAML."""
    lines = []
    for line in text.splitlines(keepends=True):
        names = _HOLE.findall(line)
        if any(values[name] is None for name in names):
            continue
        depth = len(line) - len(line.lstrip())
        lines.append(_HOLE.sub(lambda hole: _block(values[hole[1]], depth + 2), line))
    return re.sub(r" +$", "", "".join(lines), flags=re.MULTILINE)


def _git(question: str) -> Path:
    done = process.run(["git", "rev-parse", "--path-format=absolute", question])
    if done["exitCode"]:
        raise ApiError(done["output"].strip())
    return Path(done["output"].strip())


def _block(value: Any, depth: int) -> str:
    """Returns a value as YAML that stands after a key."""
    if isinstance(value, str):
        return value
    if not isinstance(value, dict) or not value:
        return json.dumps(value, ensure_ascii=False)
    return "".join(f"\n{' ' * depth}{name}: {_block(item, depth + 2) if isinstance(item, dict) else json.dumps(item, ensure_ascii=False)}"
                   for name, item in value.items())
