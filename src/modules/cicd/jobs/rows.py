"""Rows of the triggers setting."""

from collections.abc import Mapping
from typing import Any

from core.api import config
from engine.api import workflows

from ..types import Trigger


def triggers() -> Mapping[str, Trigger]:
    """Returns the rows by name."""
    found: Mapping[str, Trigger] = config.settings("cicd").get("triggers") or {}
    return found


def workflow(line: str, row: Trigger) -> str:
    """Returns the workflow of a row."""
    return row.get("workflow", line)


# Лишнее поле события отбрасывается, а лишний ключ with - ошибка строки, ее назовет запуск.
def inputs(line: str, row: Trigger, given: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the inputs of the run of a row from what its event gives."""
    declared = workflows.inputs(workflow(line, row), row.get("stage"))
    return {**{name: value for name, value in given.items() if name in declared}, **row.get("with", {})}
