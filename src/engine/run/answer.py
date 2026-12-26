"""What a run answers to a call."""

import sys
from typing import Literal, NamedTuple

from ..messages import msg
from . import ending
from .live import Live
from .state import Run


# broken - запуск остановила ошибка этого вызова.
class Answer(NamedTuple):
    """What a run waits for after a call."""

    text: str | None = None
    state: Literal["led", "stopped", "broken"] = "led"


# Службы командную строку ядра не импортируют, а предупреждают и те, которые зовет код модуля.
def warn(text: str) -> None:
    """Prints a warning that does not change the exit code."""
    print(f"ah: {text}", file=sys.stderr)


def of(live: Live) -> Answer:
    """Returns the task of a run, what it waits for or why it has stopped."""
    run = live.run
    if run.blocked:
        return Answer(_with_proposals(run, msg("run_blocked", run.blocked["reason"], run.blocked["resume"])), "broken" if live.failed else "stopped")
    if run.ended == "failed":
        return Answer(msg("run_failed", run.reason), "stopped")
    step = run.step
    if step and step.attempt:
        return Answer(live.journal.text(step.text), "stopped" if live.rejected else "led")
    if step and run.visit and step.waiting is not None:
        what = step.input.get("event") or step.input.get("action") or step.uses
        cause = step.waiting.get("cause")
        name = f"{run.visit.place}.{step.step}"
        text = msg("run_waits", name, what) + (f": {' '.join(cause.split())}" if cause else "")
        if "accept" in step.input:
            text = msg("run_waits_choice", name, step.input["accept"], step.input["revise"])
        return Answer(_with_proposals(run, text))
    if live.brief and not run.ended:
        return Answer(msg("run_goes_on", run.id, run.id))
    if run.ended == "succeeded":
        return Answer("\n".join(filter(None, (msg("run_ended", run.id), ending.told(live)))))
    return Answer(msg("run_ended", run.id) if run.ended else None)


# Решает человек, поэтому предложения идут туда, где запуск ждет его.
def _with_proposals(run: Run, text: str) -> str:
    """Adds what the agent proposes to do with the requirements."""
    return "\n".join([text, *(msg("requirement_proposed", item["action"], number, " ".join(item["reason"].split()), item["action"],
                                  number, run.id) for number, item in sorted(run.proposals.items()))])
