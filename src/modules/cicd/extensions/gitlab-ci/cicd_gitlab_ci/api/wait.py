"""Waiting for an outcome of CI."""

import time
from collections.abc import Callable
from typing import TypeVar

_PAUSE = 15

_Found = TypeVar("_Found")


# Без срока - один вопрос; у последнего ответа готовности может не быть.
def until(ready: Callable[[_Found], bool], ask: Callable[[], _Found], seconds: int) -> _Found:
    """Asks until the answer is ready or the time is over and returns the last answer."""
    end = time.monotonic() + seconds
    while True:
        found = ask()
        left = end - time.monotonic()
        if ready(found) or left <= 0:
            return found
        time.sleep(min(_PAUSE, left))
