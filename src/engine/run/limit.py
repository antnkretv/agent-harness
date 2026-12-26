"""Limit on the time of the code a step runs in this process."""

import math
import signal
import sys
import threading
import time
from collections.abc import Callable
from types import FrameType
from typing import TypeVar

from core.lib.process import Late, within

from ..definition.values import seconds

_LEAST = 0.001
_Result = TypeVar("_Result")
_ends: list[float] = []   # сроки кода, который идет сейчас: внешний раньше вложенного


class _Over(BaseException):
    """End of the time of one of the limits on its way to the code that has set it."""

    def __init__(self, level: int) -> None:
        super().__init__(level)
        self.level = level


# Сигнал обрывает и ожидание дочернего процесса, а тот при этом завершается. В Windows сигнала нет:
# там срок обрывает только команды, которые запустил код. Вне главного потока срока нет: within ядра - для одного потока.
# Код шага сам начинает запуски со своими сроками: истекший внешний срок проходит сквозь вложенный запуск.
# Это не менеджер контекста: сигнал между концом работы и его выходом прошел бы мимо обработки.
def limited(limit: str | None, work: Callable[[], _Result]) -> _Result:
    """Does work and raises Late when it takes longer than a duration."""
    if limit is None or threading.current_thread() is not threading.main_thread():
        return work()
    if sys.platform == "win32":
        return within(seconds(limit), work)
    level, before = len(_ends), signal.getsignal(signal.SIGALRM)
    try:
        try:
            signal.signal(signal.SIGALRM, _late)
            _ends.append(time.monotonic() + seconds(limit))
            _wait()
            return work()
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except _Over as over:
        if over.level != level:
            raise
        raise Late from None
    finally:
        del _ends[level:]
        signal.signal(signal.SIGALRM, before)
        _wait()


# Срок срабатывает один раз вместе со всеми вложенными: второй сигнал оборвал бы уборку, которую код начал после первого.
def _late(number: int, frame: FrameType | None) -> None:
    """Stops the code of the outermost limit that is over."""
    now = time.monotonic()
    for level, end in enumerate(_ends):
        if end <= now:
            _ends[level:] = [math.inf] * (len(_ends) - level)
            _wait()
            raise _Over(level)
    _wait()


def _wait() -> None:
    """Sets the timer to the nearest of the limits."""
    nearest = min(_ends, default=math.inf)
    if nearest != math.inf:
        signal.setitimer(signal.ITIMER_REAL, max(nearest - time.monotonic(), _LEAST))
