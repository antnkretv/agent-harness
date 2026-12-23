"""Commands in their own process group."""

import hashlib
import importlib
from collections.abc import Mapping, Sequence

from .types import ProcessResult, TextRef

# По таймауту и отмене ядро завершает всю группу процессов.


# в консоль ничего не печатается, ответ хранит только хвост вывода, целиком он уходит части, которая ведет журнал
def run(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
        timeout: float | None = None) -> ProcessResult:
    """Runs a command."""
    from ..lib.process import TAIL, execute
    from ..registry.declarations import running

    done = execute(command, cwd=cwd, env=env, timeout=timeout)
    for part in running().parts.values():
        if len(done.output) > TAIL and (part.dir / "run" / "outputs.py").is_file():
            importlib.import_module(f"{part.id}.run.outputs").keep(done.output)
    output: TextRef = {"sha256": hashlib.sha256(done.output.encode()).hexdigest(), "tail": done.output[-TAIL:]}
    return {"exitCode": done.code, "output": output, "timedOut": done.timed_out}


# ищет в PATH и в кеше инструментов; команду, которую не разобрать, не называет; cwd - от корня рабочей копии
def missing(command: str, *, cwd: str = ".") -> str | None:
    """Returns the program of a shell command when it cannot be started."""
    from ..config import current, machine
    from ..lib.process import missing

    return missing(command, current.project().workdir / cwd, machine.tools())
