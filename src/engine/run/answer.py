"""Answers of the commands about a run."""

import sys

from core.lib.refusal import NOT_CLEAN, UNAVAILABLE

from ..journal.machine import CORRELATION
from ..messages import msg
from .live import Live


# Службы командную строку ядра не импортируют, поэтому печать предупреждения у движка своя.
def warn(text: str) -> None:
    """Prints a warning that does not change the exit code."""
    print(f"ah: {text}", file=sys.stderr)


# Первая строка run, resume, skip и cancel: по ней хук узнает запуск.
def name(run: str) -> None:
    """Prints the id of a run."""
    print(f"{CORRELATION}{run}", flush=True)


# failed - запуск остановила ошибка этого вызова, а не прежнего.
def told(live: Live, was_blocked: bool = False) -> int:
    """Prints what a run waits for and returns the exit code."""
    run = live.run
    if run.blocked:
        print(msg("run_blocked", run.blocked["reason"], run.blocked["resume"]))
        return UNAVAILABLE if run.blocked["cause"] == "error" and not was_blocked else NOT_CLEAN
    if run.ended == "failed":
        print(msg("run_failed", run.reason))
        return NOT_CLEAN
    step = run.step
    if step and step.attempt:
        print(live.journal.text(step.text))
        return NOT_CLEAN if live.rejected else 0
    elif step and run.visit and step.waiting is not None:
        what = step.input.get("event") or step.input.get("action") or step.uses
        cause = step.waiting.get("cause")
        print(msg("run_waits", f"{run.visit.place}.{step.step}", what) + (f": {' '.join(cause.split())}" if cause else ""))
    elif run.ended:
        print(msg("run_ended", run.id))
    return 0
