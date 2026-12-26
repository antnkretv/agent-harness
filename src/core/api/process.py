"""Commands in their own process group."""

from collections.abc import Mapping, Sequence

from .types import ProcessResult

# По таймауту и отмене ядро завершает всю группу процессов.


# в консоль ничего не печатается; секреты в ответе не замаскированы
def run(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
        timeout: float | None = None) -> ProcessResult:
    """Runs a command."""
    raise NotImplementedError


# ищет в PATH и в кеше инструментов; команду, которую не разобрать, не называет; cwd - от корня рабочей копии
def missing(command: str, *, cwd: str = ".") -> str | None:
    """Returns the program of a shell command when it cannot be started."""
    raise NotImplementedError
