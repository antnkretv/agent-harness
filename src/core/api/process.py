"""Commands in their own process group."""

import os
import shutil
from collections.abc import Mapping, Sequence

from .types import ProcessResult

# По таймауту и отмене ядро завершает всю группу процессов.


# в консоль ничего не печатается; секреты в ответе не замаскированы
def run(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
        timeout: float | None = None) -> ProcessResult:
    """Runs a command."""
    from ..config import current
    from ..config.programs import environment
    from ..lib.process import execute
    from ..registry.calls import caller

    found = environment(current.load(), caller(), os.environ if env is None else env)
    if not isinstance(command, str):
        # Windows ищет программу по PATH самого ah, а не команды.
        command = [shutil.which(command[0], path=found["PATH"]) or command[0], *command[1:]]
    done = execute(command, cwd=cwd, env=found, timeout=timeout)
    return {"exitCode": done.code, "output": done.output, "timedOut": done.timed_out}


# ищет закрепленную версию в кеше, затем в PATH; команду, которую не разобрать, не называет; cwd - от корня рабочей копии
def missing(command: str, *, cwd: str = ".") -> str | None:
    """Returns the program of a shell command when it cannot be started."""
    from ..config import current
    from ..config.programs import missing
    from ..registry.calls import caller

    config = current.load()
    return missing(config, caller(), command, config.project.workdir / cwd)
