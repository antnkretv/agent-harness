"""Files of the working copy and the apps in the config."""

import os
import tempfile
from collections.abc import Mapping
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Any

from core.api import config, context, process
from core.api.types import ApiError

SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
SOURCES = f"{{{','.join(SUFFIXES)}}}"
"""Variants of a path mask for source files."""
GENERATED = ("**/*.gen.ts", "**/*.generated.ts")
"""Masks of source files that a program writes."""


def root() -> Path:
    """Returns the root of the working copy."""
    return _top(Path.cwd())


# Файл, который удалили без коммита, git еще называет. Зависимости и содержимое шаблонов - не код проекта.
def listed(*masks: str) -> list[str]:
    """Returns existing files of the project that match any of the masks."""
    top, files = root(), context.files(["**"])
    templates = [PurePosixPath(path).parents[1] for path in context.matching(files, ["**/.template.config/template.json"])]
    return [path for path in context.matching(files, masks) if (top / path).is_file() and "node_modules" not in PurePosixPath(path).parts
            and not any(PurePosixPath(path).is_relative_to(template) for template in templates)]


# Порожденный файл проект называет атрибутом linguist-generated в .gitattributes. Пометку, которую добавило само изменение,
# база не знает. Атрибуты базы git до 2.40 читает только из индекса.
def marked(path: str, base: str) -> bool:
    """Tells whether the project marks a file as generated at the base."""
    with tempfile.TemporaryDirectory() as place:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(place) / "index")}
        output = ""
        for args in (["read-tree", base], ["check-attr", "--cached", "linguist-generated", "--", path]):
            done = process.run(["git", *args], cwd=str(root()), env=env)
            if done["exitCode"]:
                raise ApiError(done["output"].strip())
            output = done["output"]
    return output.rstrip().endswith((": set", ": true"))


def text(path: str) -> str:
    """Returns the text of a file of the project."""
    return (root() / path).read_text(encoding="utf-8-sig", errors="replace")


def folder(path: str) -> str:
    """Returns the directory of a file."""
    return PurePosixPath(path).parent.as_posix()


def within(directory: str, path: str) -> str:
    """Returns a path or a mask given from a directory as one from the root."""
    return PurePosixPath(directory, path).as_posix()


def nearest(directory: str, *names: str) -> str | None:
    """Returns the first of the files found from a directory up to the root."""
    top, start = root(), PurePosixPath(directory)
    return next((path.as_posix() for place in (start, *start.parents) for name in names
                 if (top / (path := place / name)).is_file()), None)


def apps() -> list[Mapping[str, Any]]:
    """Returns the apps of the stack with their settings."""
    return [app for app in (config.get("stack") or {}).values() if app["use"] == "node"]


@cache
def _top(place: Path) -> Path:
    """Returns the root of the working copy around a directory."""
    done = process.run(["git", "rev-parse", "--show-toplevel"], cwd=str(place))
    if done["exitCode"]:
        raise ApiError(done["output"].strip())
    return Path(done["output"].strip())
