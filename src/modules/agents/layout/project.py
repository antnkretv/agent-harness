"""Directories of the project: ah-* files, the exclude file of git and the registry belong to the main clone."""

from pathlib import Path

from core.api import process
from core.api.types import ApiError


def root() -> Path:
    """Returns the directory of the main clone."""
    common = _git("--git-common-dir")
    return common.parent if common.name == ".git" else _git("--show-toplevel")


def workdir() -> Path:
    """Returns the directory of the working copy."""
    return _git("--show-toplevel")


def exclude_file() -> Path:
    """Returns the list of paths git ignores in this clone."""
    return _git("--git-common-dir") / "info" / "exclude"


def _git(question: str) -> Path:
    done = process.run(["git", "rev-parse", "--path-format=absolute", question])
    if done["exitCode"]:
        raise ApiError(done["output"].strip())
    return Path(done["output"].strip()).resolve()
