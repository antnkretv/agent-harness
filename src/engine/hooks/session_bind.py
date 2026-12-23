"""Learns which session has called a command of a run."""

import re

from core.config import current

from ..api.types import HookIn, HookOut, RunView
from ..journal import machine
from ..journal.log import Draft, of_project, records_in
from ..messages import msg
from ..run.gates import agent_of
from ..run.live import opened

_ID = re.compile(rf"^{re.escape(machine.CORRELATION)}([0-9a-f-]{{36}})\s*$", re.MULTILINE)


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.after":
        return None
    found = _ID.search(event.get("output", ""))
    call = machine.called(found[1]) if found else None
    if found is None or call is None:
        return None
    config = current.valid()
    journal = of_project(config)
    with journal.reading() as group:
        records = records_in(group, found[1]) if group else []
    if not records:
        return None
    live, session = opened(config, journal, records, lambda text: None), event["session"]
    agent = agent_of(config, event["agent"])
    live.agent = agent.id if agent else None
    workflow, prefix = live.run.workflow, agent.data["capabilities"].get("skillPrefix", "/") if agent else "/"
    if call["command"] != "run":
        live.emit(Draft("engine/session.called", {"command": call["command"], "session": session}))
        return None
    if run and run["run"] != found[1] and machine.asked(session) != workflow:
        if call["began"]:
            live.emit(Draft("engine/session.called", {"command": "run", "session": session}))
        return {"decision": "context", "context": msg("session_elsewhere", found[1], run["run"], f"{prefix}ah-{workflow}")}
    if live.run.sessions[-1:] != [session]:
        live.emit(Draft("engine/session.bound", {"session": session}))
    machine.bind(session, found[1])
    return None
