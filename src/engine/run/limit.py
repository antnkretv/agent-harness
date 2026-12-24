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


class Late(BaseException):
    """End of the time of a step, which code of a module cannot take for its own failure."""


# Сигнал обрывает и ожидание дочернего процесса, а тот при этом завершается. В Windows и вне главного потока оборвать нечем.
@contextmanager
def limited(limit: str | None) -> Iterator[None]:
    """Raises Late when the code inside takes longer than a duration."""
    if sys.platform == "win32" or limit is None or threading.current_thread() is not threading.main_thread():
        yield
        return

    def late(number: int, frame: FrameType | None) -> None:
        raise Late

    before, began = signal.signal(signal.SIGALRM, late), time.monotonic()
    left, _ = signal.setitimer(signal.ITIMER_REAL, max(seconds(limit), _LEAST))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
        if left:   # шаг внешнего запуска, код которого начал этот
            signal.setitimer(signal.ITIMER_REAL, max(left - (time.monotonic() - began), _LEAST))
