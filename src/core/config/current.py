"""Project and config of the current directory."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from ..api.types import InstallMode
from ..lib.refusal import INVALID, Refusal
from ..messages import msg
from ..registry.declarations import Registry, running
from .effective import Config
from .project import Project, find, here

_draft: ContextVar[Config | None] = ContextVar("draft", default=None)


def project() -> Project:
    """Returns the git repository of the current directory."""
    found = find(here())
    if found is None:
        raise Refusal(INVALID, msg("no_project"))
    return found


# texts заменяет содержимое файлов слоев, mode - режим установки проекта.
def load(texts: Mapping[Path, str] | None = None, mode: InstallMode | None = None) -> Config:
    """Reads the config, valid or not."""
    draft = _draft.get()
    if draft and texts is None:
        return draft
    here = project()
    return Config(here, Registry(running(), here.ah), texts=texts, mode=mode)


@contextmanager
def drafted(config: Config) -> Iterator[None]:
    """Makes a config that is not written yet the current one."""
    token = _draft.set(config)
    try:
        yield
    finally:
        _draft.reset(token)


def valid() -> Config:
    """Reads the config and refuses an invalid one."""
    return load().require_valid()
