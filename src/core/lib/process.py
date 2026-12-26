"""Child processes in their own process group."""

import math
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

# От чьего имени свое расширение с кодом зовет ah call.
CALLER_ENV = "AH_EXTENSION"

# Сколько секунд вложенный ah ждет свою команду при отмене.
GRACE_ENV = "AH_GRACE"

TAIL = 2000
"""Characters of a long output that are kept inline."""


_Result = TypeVar("_Result")
_ends: list[float] = []   # сроки по time.monotonic: внешний раньше вложенного


class Late(BaseException):
    """End of the time of some code, which that code cannot take for its own failure."""


class _Over(BaseException):
    """End of the time of one of the limits on its way to the code that has set it."""

    def __init__(self, level: int) -> None:
        super().__init__(level)
        self.level = level


# errors отделен от output, только если у команды есть ввод.
@dataclass(frozen=True)
class Completed:
    """Finished command with its whole output."""

    code: int
    output: str
    timed_out: bool = False
    errors: str = ""


# Для одного потока. Обрывает только команды execute: код между ними и команды git ядра идут до конца. Уборка после оборванной
# команды пройдет, а если срок истек между командами, следующая не начнется, чем бы она ни была.
def within(limit: float, work: Callable[[], _Result]) -> _Result:
    """Does work and raises Late when a command of it runs after its seconds are over."""
    level = len(_ends)
    _ends.append(time.monotonic() + limit)
    try:
        return work()
    except _Over as over:
        if over.level != level:
            raise
        raise Late from None
    finally:
        del _ends[level:]


# Программа не запустилась - код 126 или 127.
def execute(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
            timeout: float | None = None, stdin: bytes | None = None) -> Completed:
    """Runs a command, a string through the shell."""
    _check()
    # Вложенный ah держит свою команду в другой группе и завершает ее сам, поэтому ждет меньше внешнего.
    nested = {**(os.environ if env is None else env), GRACE_ENV: str(_grace() / 2)}
    # Файл, а не канал: фоновый потомок держит канал открытым, и чтение не закончится вместе с командой.
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        given.write(stdin or b"")
        given.seek(0)
        try:
            process = subprocess.Popen(command, shell=isinstance(command, str), cwd=cwd, env=nested, stdin=given,
                                       stdout=output, stderr=subprocess.STDOUT if stdin is None else errors,
                                       start_new_session=True)
        except FileNotFoundError as error:
            return Completed(127, str(error))
        except OSError as error:
            return Completed(126, str(error))
        timed_out = False
        left = min(math.inf if timeout is None else timeout, min(_ends, default=math.inf) - time.monotonic())
        try:
            process.wait(None if left == math.inf else max(left, 0))
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill(process)
            _check()
        except BaseException:
            _kill(process)
            raise
        output.seek(0)
        errors.seek(0)
        return Completed(process.returncode, output.read().decode("utf-8", "replace"), timed_out,
                         errors.read().decode("utf-8", "replace"))


def program(command: str) -> str | None:
    """Returns the program of a shell command if it can be told."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    return next((word.lstrip("(") for word in words if "=" not in word), None)


# None - и когда программу по команде не понять.
def missing(command: str, directory: Path, path: str) -> str | None:
    """Returns the program of a shell command that is not found in path."""
    name = program(command)
    if not name or shutil.which(name, path=path):
        return None
    if sys.platform == "win32":
        return None if (directory / name).exists() else name
    # Встроенные команды оболочки и пути от каталога команды знает только оболочка.
    found = subprocess.run(["sh", "-c", 'command -v "$1"', "sh", name], cwd=directory if directory.is_dir() else None,
                           capture_output=True, check=False)
    return None if found.returncode == 0 else name


# Срок срабатывает один раз вместе со всеми вложенными: второй оборвал бы уборку, которую код начал после первого.
def _check() -> None:
    """Stops the code of the outermost limit that is over."""
    now = time.monotonic()
    level = next((number for number, end in enumerate(_ends) if end <= now), None)
    if level is not None:
        _ends[level:] = [math.inf] * (len(_ends) - level)
        raise _Over(level)


def _grace() -> float:
    """Returns the seconds a cancelled command has to finish by itself."""
    return float(os.environ.get(GRACE_ENV, 4))


def _kill(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        deadline = time.monotonic() + _grace()
        left = True
        try:
            left = _signal(process, signal.SIGTERM)
            while left and time.monotonic() < deadline:
                time.sleep(0.02)
                process.poll()
                left = _signal(process, 0)
        finally:
            if left:
                _signal(process, signal.SIGKILL)
    process.wait()


def _signal(process: subprocess.Popen[bytes], number: int) -> bool:
    """Signals the group of a command and tells whether it is still there."""
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        return False
    return True
