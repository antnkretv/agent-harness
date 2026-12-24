"""Limit on the time of the code a step runs in this process."""

import signal
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType

from ..definition.values import seconds

_LEAST = 0.001


_ends: list[float] = []   # сроки кода, который идет сейчас: внешний раньше вложенного


class Late(BaseException):
    """End of the time of a step, which code of a module cannot take for its own failure."""


class _Over(BaseException):
    """End of the time of one of the limits on its way to the code that has set it."""

    def __init__(self, level: int) -> None:
        super().__init__(level)
        self.level = level


# Сигнал обрывает и ожидание дочернего процесса, а тот при этом завершается. В Windows и вне главного потока оборвать нечем.
# Код шага сам начинает запуски со своими сроками: истекший внешний срок проходит сквозь вложенный запуск.
@contextmanager
def limited(limit: str | None) -> Iterator[None]:
    """Raises Late when the code inside takes longer than a duration."""
    if sys.platform == "win32" or limit is None or threading.current_thread() is not threading.main_thread():
        yield
        return

    level, before = len(_ends), signal.signal(signal.SIGALRM, _late)
    _ends.append(time.monotonic() + seconds(limit))
    try:
        _wait()
        yield
    except _Over as over:
        if over.level != level:
            raise
        raise Late from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        del _ends[level:]
        signal.signal(signal.SIGALRM, before)
        _wait()


def _late(number: int, frame: FrameType | None) -> None:
    """Stops the code of the outermost limit that is over."""
    now = time.monotonic()
    for level, end in enumerate(_ends):
        if end <= now:
            raise _Over(level)
    _wait()


def _wait() -> None:
    """Sets the timer to the nearest of the limits."""
    if _ends:
        signal.setitimer(signal.ITIMER_REAL, max(min(_ends) - time.monotonic(), _LEAST))
