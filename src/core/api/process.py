"""Step and gate commands in their own process group."""

from collections.abc import Mapping, Sequence

from .types import ProcessResult

# По таймауту и отмене ядро завершает всю группу процессов.


# в консоль ничего не печатается, полный текст ложится в журнал
def run(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
        timeout: float | None = None) -> ProcessResult:
    """Runs a command."""
    from ..process import execute, reference

    done = execute(command, cwd=cwd, env=env, timeout=timeout)
    return {"exitCode": done.code, "output": reference(done.output), "timedOut": done.timed_out}
