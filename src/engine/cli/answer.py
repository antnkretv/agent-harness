"""Printing of what a run answers to a command."""

from core.lib.refusal import NOT_CLEAN, UNAVAILABLE

from ..journal.machine import CORRELATION
from ..run.answer import Answer

_CODES = {"led": 0, "stopped": NOT_CLEAN, "broken": UNAVAILABLE}


# Первая строка run, resume, skip и cancel: по ней хук узнает запуск. Печатается до шагов: они бывают долгими.
def name(run: str) -> None:
    """Prints the id of a run."""
    print(f"{CORRELATION}{run}", flush=True)


def show(answer: Answer) -> int:
    """Prints an answer and returns the exit code."""
    if answer.text is not None:
        print(answer.text)
    return _CODES[answer.state]
