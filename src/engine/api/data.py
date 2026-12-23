"""Sole access of step and gate code to the data the stages of a run share."""

from typing import Any

# Модули базу запуска не читают: значения им передают параметры шага. Функции зовет код этапа, например его гейт.


# имя - из reads этапа, иначе DataError; значения нет - None; вне запуска - NoRun
def read(name: str) -> Any:
    """Returns the last value of the data in the run."""
    raise NotImplementedError


# имя - из writes этапа, у которого вместо выражения null, иначе DataError; тип сверяется сразу. Значение появляется вместе с
# концом этапа, повтор оборванного этапа пишет его заново. Вне запуска - NoRun
def write(name: str, value: object) -> None:
    """Gives a value to the data the stage writes."""
    raise NotImplementedError
