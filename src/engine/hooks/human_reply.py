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
    choice = _choice(text, here.run.step)
    if choice == "revise":
        return {"decision": "context", "context": msg("reply_expected")}
    service = Service(current.valid(), answer.warn)
    try:
        told = answer.of(service.lead(run["run"], lambda live: reply(live, None if choice == "accept" else text, "message"), wait=0, brief=True))
    except Refusal as refusal:
        return {"decision": "deny", "reason": str(refusal)}
    return {"decision": "context", "context": msg("reply_taken", (told.text or "").strip())}


# Вопросительный знак остается: "Принять как есть?" - вопрос, а не согласие.
def _choice(text: str, step: StepRun | None) -> str | None:
    """Returns the choice of the step a message names by its words or number."""
    if step is None or "accept" not in step.input:
        return None
    for number, choice in enumerate(("accept", "revise"), 1):
        words = _plain(step.input[choice])
        if _plain(text) in (str(number), words, f"{number}. {words}", f"{number}) {words}"):
            return choice
    return None


def _plain(text: str) -> str:
    """Returns a text without case, quotes around it, the last mark and extra spaces."""
    return " ".join(text.strip("\"'`«»“”*.!, \n\t").split()).casefold()
