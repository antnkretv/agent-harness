"""Gives a session that starts again the task of its run."""

from ..api.types import HookIn, HookOut, RunView
from ..run import answer
from ..run.here import live


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    here = live()
    if here.run.blocked:
        return {"decision": "context", "context": answer.of(here).text or ""}
    step = here.run.step
    text = here.journal.text(step.text) if step and step.attempt else None
    return {"decision": "context", "context": text} if text else None
