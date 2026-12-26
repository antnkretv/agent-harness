"""Lock of a run: one process of the engine leads it at a time."""

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from core.config.project import Project
from core.lib.refusal import UNAVAILABLE, Refusal

from ..journal.log import own_directory
from ..messages import msg

_STEP = 0.05

if sys.platform == "win32":
    import msvcrt

    def _taken(file: IO[bytes]) -> bool:
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _free(file: IO[bytes]) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _taken(file: IO[bytes]) -> bool:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _free(file: IO[bytes]) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)


# Блокировку держит система: оборванный процесс ее не оставляет. wait - сколько секунд ждать.
@contextmanager
def held(project: Project, run: str, wait: float) -> Iterator[None]:
    """Holds the lock of a run."""
    directory = _directory(project)
    own_directory(directory)
    deadline = time.monotonic() + wait
    with (directory / run).open("a+b") as file:
        while not _taken(file):
            if time.monotonic() >= deadline:
                raise Refusal(UNAVAILABLE, msg("run_busy", run))
            time.sleep(_STEP)
        try:
            yield
        finally:
            _free(file)


# Файлы законченного запуска больше никому не нужны.
def forget(project: Project, run: str) -> None:
    """Removes the lock files of a run."""
    try:
        for file in _directory(project).glob(f"{run}*"):
            file.unlink(missing_ok=True)
    except OSError:   # Windows не удаляет открытый файл
        return


def _directory(project: Project) -> Path:
    return project.ah / "locks"
