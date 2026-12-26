"""Sole access of step and gate code to the data the stages of a run share."""

from typing import Any

from ..messages import msg
from .types import DataError

# Модули хранилище не читают: значения им передают параметры шага. Функции зовет код этапа, например его гейт.


# имя - из reads этапа, иначе DataError; значения нет - None; вне запуска - NoRun
def read(name: str) -> Any:
    """Returns the last value of the data in the run."""
    from ..run.here import live, stage

    here = live()
    if name not in stage(here).data.get("reads", {}):
        raise DataError(msg("data_undeclared", name, "reads"))
    return here.run.data.get(name)


# имя - из writes этапа, у которого вместо выражения null, иначе DataError; тип сверяется сразу. Значение появляется вместе с
# концом этапа, повтор оборванного этапа пишет его заново. Вне запуска - NoRun
def write(name: str, value: object) -> None:
    """Gives a value to the data the stage writes."""
    from core.registry.typecheck import problem

    from ..definition.data import hint
    from ..run.here import live, stage

    here = live()
    writes = stage(here).data.get("writes", {})
    if name not in writes or writes[name] is not None:
        raise DataError(msg("data_undeclared", name, "writes"))
    wrong = None if value is None else problem(value, hint(here.workflow, here.scope.data[name]), name)
    if wrong:
        raise DataError(wrong)
    here.journal.give(here.run.id, here.run.step.step if here.run.step else None, name, value)
