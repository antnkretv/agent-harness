"""Takes the flags of a run from a message with the skill of a workflow."""

from core.config import current
from core.lib.refusal import Refusal

from ..api.types import HookIn, HookOut, RunView
from ..journal import machine
from ..run.flags import read
from ..run.gates import agent_of, skill_prefix


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "prompt.submit" or event.get("asked"):
        return None
    config = current.valid()
    try:
        prefix = skill_prefix(agent_of(config, event["agent"]))
        found = read(config, event["prompt"], "message" if event["human"] else "session", prefix)
    except Refusal as refusal:
        return {"decision": "deny", "reason": str(refusal)}
    if found:
        machine.tell(event["session"], str(config.project.workdir), *found)
    return None
