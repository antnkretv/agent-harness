"""Packages of the project and their scripts."""

import json
from pathlib import Path
from typing import Any

from core.api import context
from core.api.types import ApiError

from ..messages import msg
from .files import folder, listed, nearest, root, text


def package(path: str) -> dict[str, Any]:
    """Returns the content of package.json."""
    try:
        found = json.loads(text(path))
    except (OSError, ValueError) as error:
        raise ApiError(msg("node_unreadable", path, error)) from None
    return found if isinstance(found, dict) else {}


# Пакет без скриптов - библиотека, проверять в нем нечего.
def found(start: Path) -> dict[str, str]:
    """Returns package.json of each app by the directory of the app."""
    top = root()
    packages = {folder(path): path for path in listed("**/package.json") if (top / path).is_relative_to(start)}
    return {directory: path for directory, path in sorted(packages.items())
            if scripts(path) and not _members(directory, package(path), packages)}


def scripts(path: str) -> dict[str, str]:
    declared = package(path).get("scripts")
    return declared if isinstance(declared, dict) else {}


# Зависимости ставятся там, где лежит lock-файл workspace.
def place(directory: str) -> str:
    """Returns the directory where dependencies of an app are installed."""
    lock = nearest(directory, "package-lock.json")
    return folder(lock) if lock else directory


def npm(directory: str) -> str:
    """Returns the version of npm that package.json asks for."""
    path = "package.json" if directory == "." else f"{directory}/package.json"
    if not (root() / path).is_file():
        return ""
    declared = package(path)
    engine = (declared.get("devEngines") or {}).get("packageManager")
    if isinstance(engine, dict) and engine.get("name", "npm") == "npm" and engine.get("version"):
        return str(engine["version"])
    name, _, version = str(declared.get("packageManager") or "").partition("@")
    return version.partition("+")[0] if name == "npm" else ""


def _members(directory: str, declared: dict[str, Any], packages: dict[str, str]) -> list[str]:
    """Returns packages of a workspace."""
    spaces = declared.get("workspaces") or []
    patterns = spaces.get("packages", []) if isinstance(spaces, dict) else spaces
    prefix = "" if directory == "." else f"{directory}/"
    masks = [f"{prefix}{pattern.removeprefix('./').rstrip('/')}" for pattern in patterns]
    return context.matching([other for other in packages if other != directory], masks)
