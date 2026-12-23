"""Gate output parsing and gate runs."""

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .types import ApiError, ConfigError, GateFormat, GateResult
from ..lib.refusal import raised_as

# Своих гейтов у ядра нет.

# статус error, а не находка
NOT_STARTED: tuple[int, int] = (126, 127)
"""Exit codes of a tool that did not start."""


def parse(gate: str, format: GateFormat, output: str, exit_code: int, *, pattern: str | None = None) -> GateResult:
    """Parses command output into findings."""
    from ..config import project
    from ..gates import formats

    found = project.find(Path.cwd())
    root = found.workdir if found else Path.cwd()
    return formats.parse(gate, format, output, exit_code, pattern, root=root, directory=root)


# без ids - все включенные, чьи paths совпали с измененными файлами; on - только гейты с этой меткой в поле on;
# base - от какой ветки считать измененное, без нее - настройка base
def run(ids: Iterable[str] | None = None, *, on: str | None = None, files: Iterable[str] | None = None,
        base: str | None = None) -> list[GateResult]:
    """Runs gates."""
    from ..config import current
    from ..gates import gates
    from ..lib.refusal import INVALID, Refusal

    try:
        return gates.run(current.valid(), ids, on=on, files=files, base=base)
    except Refusal as refusal:
        raise (ConfigError if refusal.code == INVALID else ApiError)(str(refusal)) from None


# вместе с гейтами, которые владелец включает без записи в checks
def declared() -> dict[str, Mapping[str, Any]]:
    """Returns declarations of gates that work in the project by id."""
    from ..config import current
    from ..gates import gates

    with raised_as(ConfigError):
        return {gate.id: gate.spec for gate in gates.working(current.valid())}
