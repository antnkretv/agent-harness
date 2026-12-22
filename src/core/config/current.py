"""Project and config of the current directory."""

from collections.abc import Mapping
from pathlib import Path

from ..refusal import INVALID, Refusal
from ..registry.declarations import Registry, running
from .effective import Config
from .project import Project, find


def project() -> Project:
    """Returns the git repository of the current directory."""
    found = find(Path.cwd())
    if found is None:
        raise Refusal(INVALID, "not in a git repository with agent-harness. Run in the project: ah init")
    return found


def load(texts: Mapping[Path, str] | None = None) -> Config:
    """Reads the config, valid or not; texts replace the content of layer files."""
    here = project()
    return Config(here, Registry(running(), here.ah), texts=texts)


def valid() -> Config:
    """Reads the config and refuses an invalid one."""
    return load().require_valid()
