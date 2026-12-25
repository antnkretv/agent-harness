"""Takes the message of a human as the answer a step waits for."""

from core.config import current
from core.lib.refusal import Refusal

from ..api.types import HookIn, HookOut, RunView
from ..messages import msg
from ..run import answer
from ..run.gates import agent_of, skill_prefix
from ..run.here import live
from ..run.human import is_command
from ..run.service import Service, reply, waits_for_human
from ..run.state import StepRun


# Команда и скилл - не ответ, а на вопрос процедуры отвечают ее процессу.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "prompt.submit" or run is None or not event["human"] or run.get("procedure"):
        return None
    text, here = event["prompt"].strip(), live()
    skill = f"{skill_prefix(agent_of(here.config, event['agent']))}ah-"
    if not text or is_command(text) or text.startswith(("/", skill)) or run["state"] != "waiting" or not waits_for_human(here.run):
        return None
    accepted = _same(text, here.run.step, "accept")
    if _same(text, here.run.step, "revise"):
        return {"decision": "context", "context": msg("reply_expected")}
    service = Service(current.valid(), answer.warn)
    try:
        told = answer.of(service.lead(run["run"], lambda live: reply(live, None if accepted else text, "message"), wait=0, brief=True))
    except Refusal as refusal:
        return {"decision": "deny", "reason": str(refusal)}
    return {"decision": "context", "context": msg("reply_taken", (told.text or "").strip())}


def _same(text: str, step: StepRun | None, choice: str) -> bool:
    """Tells whether a message is a choice of the step."""
    given = step.input.get(choice) if step else None
    return given is not None and text.rstrip(".!").casefold() == given.casefold()
