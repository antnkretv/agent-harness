"""ESLint of an app."""

from pathlib import Path

from core.api import process
from core.api.types import ProcessResult

from ..repo.files import nearest, root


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
