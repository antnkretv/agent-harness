"""Project and config of the current directory."""

from collections.abc import Mapping
from pathlib import Path

from ..api.types import InstallMode
from ..lib.refusal import INVALID, Refusal
from ..messages import msg
from ..registry.declarations import Registry, running
from .effective import Config
from .project import Project, find


def project() -> Project:
    """Returns the git repository of the current directory."""
    found = find(Path.cwd())
    if found is None:
        raise Refusal(INVALID, msg("no_project"))
    return found


# texts заменяет содержимое файлов слоев, mode - режим установки проекта.
def load(texts: Mapping[Path, str] | None = None, mode: InstallMode | None = None) -> Config:
    """Reads the config, valid or not."""
    here = project()
    return Config(here, Registry(running(), here.ah), texts=texts, mode=mode)


def valid() -> Config:
    """Reads the config and refuses an invalid one."""
    return load().require_valid()
