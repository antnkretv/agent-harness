"""Test kinds the run was asked for and scenarios of a kind."""

from pathlib import PurePosixPath

from core.api import config
from core.api import context as copy
from core.api.types import ApiError
from engine.api import context

from ..messages import msg
from ..types import TestKind

SETTING = "workflows.issue-dev.settings.tests"


def chosen() -> dict[str, TestKind]:
    """Returns the kinds of the input tests by name."""
    known = config.get(SETTING) or {}
    names = [name.strip() for name in context.current()["inputs"]["tests"].split(",") if name.strip()]
    if unknown := [name for name in names if name not in known]:
        raise ApiError(msg("kind_unknown", ", ".join(unknown)))
    return {name: known[name] for name in names}


# Состав внешнего источника знает только роль tester.
# Каталог сравнивается как путь: в маске [1] стало бы набором знаков, а ./ и // не совпали бы ни с чем.
def scenarios(directory: str) -> list[str] | None:
    """Returns the files of scenarios in a directory of the project, nothing for an external source."""
    if "://" in directory:
        return None
    place = PurePosixPath(directory.strip("/"))
    return [name for name in copy.files(["**/*.yaml"]) if PurePosixPath(name).parent == place]
