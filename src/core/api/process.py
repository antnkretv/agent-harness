"""Commands in their own process group."""

from collections.abc import Mapping, Sequence

from .types import ProcessResult

# По таймауту и отмене ядро завершает всю группу процессов.


# в консоль ничего не печатается; секреты в ответе не замаскированы
def run(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
        timeout: float | None = None) -> ProcessResult:
    """Runs a command."""
    from ..lib.process import execute

    done = execute(command, cwd=cwd, env=env, timeout=timeout)
    return {"exitCode": done.code, "output": done.output, "timedOut": done.timed_out}


# ищет в PATH и в кеше инструментов; команду, которую не разобрать, не называет; cwd - от корня рабочей копии
def missing(command: str, *, cwd: str = ".") -> str | None:
    """Returns the program of a shell command when it cannot be started."""
    from ..config import current, machine
    from ..lib.process import missing

    return missing(command, current.project().workdir / cwd, machine.tools())
