"""Learns which session has called a command of a run."""

import re

from core.config import current

from ..api.types import HookIn, HookOut, RunView
from ..journal import machine
from ..journal.log import Draft, of_project
from ..messages import msg
from ..run.answer import warn
from ..run.gates import agent_of, skill_prefix
from ..run.live import Live
from ..run.state import Run

_ID = re.compile(rf"^{re.escape(machine.CORRELATION)}([0-9a-f-]{{36}})\s*$", re.MULTILINE)


# Одна команда оболочки зовет ah не один раз.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.after":
        return None
    texts = []
    for name in dict.fromkeys(_ID.findall(event.get("output", ""))):
        call = machine.called(name)
        found = _taken(event, name, call, run) if call else None
        if found and found["decision"] == "context":
            texts.append(found["context"])
    return {"decision": "context", "context": "\n\n".join(texts)} if texts else None


def _taken(event: HookIn, name: str, call: machine.Waiting, run: RunView | None) -> HookOut | None:
    """Tells the journal which session has made a call."""
    config = current.valid()
    journal = of_project(config, warn)
    records = journal.whole(name)
    if not records:
        return None
    live, session = Live(config, journal, Run(name, records), warn), event["session"]
    agent = agent_of(config, event["agent"])
    live.agent = agent.id if agent else None
    workflow, prefix = live.run.workflow, skill_prefix(agent)
    if call["command"] != "run":
        live.emit(Draft("engine/session.called", {"command": call["command"], "session": session}))
        return None
    if run and run["run"] != name and machine.asked(session) != workflow:
        if call["began"]:
            live.emit(Draft("engine/session.called", {"command": "run", "session": session}))
        return {"decision": "context", "context": msg("session_elsewhere", name, run["run"], f"{prefix}ah-{workflow}")}
    if live.run.sessions[-1:] != [session]:
        live.emit(Draft("engine/session.bound", {"session": session}))
    machine.bind(session, name)
    return None
