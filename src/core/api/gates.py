"""Gate output parsing and gate runs."""

from collections.abc import Iterable
from pathlib import Path

from .types import GateFormat, GateResult

# Своих гейтов у ядра нет.

# Гейт с requires на агенте без этих событий: ядро сверяет его после шага по fallback - события tool.after или
# действие agents.transcript; нечем - гейт пропускается, событие core/gate.skipped, находка doctor core/capabilities.
# Гейт agents/parallel у агента без возможности parallel пропускается так же. ah workflow run из-за этого не отказывает.

# статус error, а не находка
NOT_STARTED: tuple[int, int] = (126, 127)
"""Exit codes of a tool that did not start."""


def parse(gate: str, format: GateFormat, output: str, exit_code: int, *, pattern: str | None = None) -> GateResult:
    """Parses command output into findings."""
    from ..acceptance import formats
    from ..config import project

    found = project.find(Path.cwd())
    root = found.workdir if found else Path.cwd()
    return formats.parse(gate, format, output, exit_code, pattern, root=root, directory=root)


# без ids - все включенные, чьи paths совпали с измененными файлами; ci=True - только гейты с полем ci
def run(ids: Iterable[str] | None = None, *, step: str | None = None, files: Iterable[str] | None = None, ci: bool = False) -> list[GateResult]:
    """Runs gates."""
    from ..acceptance import gates
    from ..config import current
    from ..refusal import INVALID, Refusal
    from .types import ApiError, ConfigError

    try:
        return gates.run(current.valid(), ids, step=step, files=files, ci=ci)
    except Refusal as refusal:
        raise (ConfigError if refusal.code == INVALID else ApiError)(str(refusal)) from None
