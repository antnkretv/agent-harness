"""Gate output parsing and gate runs."""

from collections.abc import Iterable

from .types import GateFormat, GateResult

# Своих гейтов у ядра нет.

# Гейт с requires на агенте без этих событий: ядро сверяет его после шага по fallback - события tool.after или
# действие agents.transcript; нечем - гейт пропускается, событие core/gate.skipped, находка doctor core/capabilities.
# Гейт agents/parallel у агента без возможности parallel пропускается так же. ah run из-за этого не отказывает.

# статус error, а не находка
NOT_STARTED: tuple[int, int] = (126, 127)
"""Exit codes of a tool that did not start."""


def parse(gate: str, format: GateFormat, output: str, exit_code: int, *, pattern: str | None = None) -> GateResult:
    """Parses command output into findings."""
    raise NotImplementedError


# без ids - все включенные, чьи paths совпали с измененными файлами; ci=True - только гейты с полем ci
def run(ids: Iterable[str] | None = None, *, step: str | None = None, files: Iterable[str] | None = None, ci: bool = False) -> list[GateResult]:
    """Runs gates."""
    raise NotImplementedError
