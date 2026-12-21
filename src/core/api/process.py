"""Step and gate commands in their own process group."""

from collections.abc import Mapping, Sequence

from .types import ProcessResult

# По таймауту и отмене ядро завершает всю группу процессов.


# в консоль ничего не печатается, полный текст ложится в журнал
def run(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
        timeout: float | None = None) -> ProcessResult:
    """Runs a command."""
    raise NotImplementedError
