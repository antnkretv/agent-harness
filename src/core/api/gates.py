"""Gate output parsing and gate runs."""

from collections.abc import Iterable, Mapping
from typing import Any

from .types import GateFormat, GateResult

# Своих гейтов у ядра нет.

# статус error, а не находка
NOT_STARTED: tuple[int, int] = (126, 127)
"""Exit codes of a tool that did not start."""


def parse(gate: str, format: GateFormat, output: str, exit_code: int, *, pattern: str | None = None) -> GateResult:
    """Parses command output into findings."""
    raise NotImplementedError


# без ids - все включенные, чьи paths совпали с измененными файлами; on - только гейты с этой меткой в поле on;
# base - от какой ветки считать измененное, без нее - настройка base
def run(ids: Iterable[str] | None = None, *, on: str | None = None, files: Iterable[str] | None = None,
        base: str | None = None) -> list[GateResult]:
    """Runs gates."""
    raise NotImplementedError


# вместе с гейтами, которые владелец включает без записи в checks
def declared() -> dict[str, Mapping[str, Any]]:
    """Returns declarations of gates that work in the project by id."""
    raise NotImplementedError
