"""Child processes in their own process group."""

import hashlib
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .api.types import TextRef
from .config import machine
from .names import GRACE_ENV

TAIL = 2000
"""Characters of a long output that are kept inline."""


@dataclass(frozen=True)
class Completed:
    """Finished command with its whole output; stderr is apart only for a command with input."""

    code: int
    output: str
    timed_out: bool = False
    errors: str = ""


def reference(text: str) -> TextRef:
    """Returns the hash and the tail of a long text."""
    return {"sha256": hashlib.sha256(text.encode()).hexdigest(), "tail": text[-TAIL:]}


def _signal(process: subprocess.Popen[bytes], number: int) -> bool:
    """Signals the group of a command; False when the group is gone."""
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        return False
    return True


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


def execute(command: str | Sequence[str], *, cwd: str | None = None, env: Mapping[str, str] | None = None,
            timeout: float | None = None, stdin: bytes | None = None) -> Completed:
    """Runs a command, a string through the shell; a program that did not start gives 126 or 127."""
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
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill(process)
        except BaseException:
            _kill(process)
            raise
        output.seek(0)
        errors.seek(0)
        return Completed(process.returncode, output.read().decode("utf-8", "replace"), timed_out,
                         errors.read().decode("utf-8", "replace"))


def missing(command: str, directory: Path) -> str | None:
    """Returns the program of a shell command when it cannot be started; None when it can or is not clear."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    program = next((word.lstrip("(") for word in words if "=" not in word), None)
    if not program or (machine.cache() / "tools" / program).is_dir() or shutil.which(program):
        return None
    if sys.platform == "win32":
        return None if (directory / program).exists() else program
    # Встроенные команды оболочки и пути от каталога команды знает только оболочка.
    found = subprocess.run(["sh", "-c", 'command -v "$1"', "sh", program], cwd=directory if directory.is_dir() else None,
                           capture_output=True, check=False)
    return None if found.returncode == 0 else program
