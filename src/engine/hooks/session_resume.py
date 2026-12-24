"""Gives a session that starts again the task of its run."""

from ..api.types import HookIn, HookOut, RunView
from ..messages import msg
from ..run import answer
from ..run.here import live


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    here = live()
    if here.run.blocked:
        return {"decision": "context", "context": answer.of(here).text or ""}
    step = here.run.step
    # Запуск встал перед долгим шагом, его процесс оборвали, или он опрашивает действие модуля: все это ведет дальше одна команда.
    if here.run.status == "running" or (step and step.uses == "wait" and "action" in step.input):
        return {"decision": "context", "context": msg("run_goes_on", here.run.id, here.run.id)}
    text = here.journal.text(step.text) if step and step.attempt else None
    return {"decision": "context", "context": text} if text else None
