"""Learns which session has called a command of a run."""

import re
from collections.abc import Callable

from core.config import current

from ..api.types import HookIn, HookOut, RunView
from ..definition.places import short_name
from ..journal import machine
from ..journal.log import Draft, of_project
from ..messages import msg
from ..run.answer import warn
from ..run.gates import agent_of, skill_prefix
from ..run.live import note
from ..run.state import Run

_ID = re.compile(rf"^{re.escape(machine.CORRELATION)}([0-9a-f-]{{36}})\s*$", re.MULTILINE)


# Одна команда оболочки зовет ah не один раз.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.after":
        return None
    texts, leads = [], run["run"] if run else None
    for name in dict.fromkeys(_ID.findall(event.get("output", ""))):
        call = machine.waiting(name)
        if call is None and machine.leads(event["session"]) != name:
            continue
        leads, text = _taken(event, name, call, leads)
        if text:
            texts.append(text)
    return {"decision": "context", "context": "\n\n".join(texts)} if texts else None


def _taken(event: HookIn, name: str, call: machine.Waiting | None, leads: str | None) -> tuple[str | None, str | None]:
    """Tells the journal which session has made a call, returns the run the session leads now and a text for the agent."""
    config = current.valid()
    journal = of_project(config, warn)
    records = journal.whole(name)
    if not records:
        if call:
            machine.take(name, call)
        return leads, None
    run, session, agent = Run(name, records), event["session"], agent_of(config, event["agent"])

    def called(command: str) -> None:
        note(config, journal, run, warn, Draft("engine/session.called", {"command": command, "session": session}),
             agent.id if agent else None)

    def bound(wanted: Callable[[Run], bool]) -> None:
        note(config, journal, run, warn, Draft("engine/session.bound", {"session": session}), agent.id if agent else None, wanted)

    # Хук оборвали между состоянием машины и журналом: привязку доводит повтор события.
    if call is None:
        if not run.ended and session not in run.sessions:
            bound(lambda present: session not in present.sessions)
        return leads, None
    if call["command"] != "run":
        if machine.take(name, call):
            called(call["command"])
        return leads, None
    if leads not in (None, name) and machine.asked(session) != run.workflow:
        if machine.take(name, call) and call["began"]:
            called("run")
        workflow = config.owners.get(run.workflow)
        skill = workflow and short_name(workflow) or run.workflow
        return leads, msg("session_elsewhere", name, leads, f"{skill_prefix(agent)}ah-{skill}")
    if not machine.take(name, call, session):
        return leads, None
    bound(lambda present: present.sessions[-1:] != [session])
    return None if run.ended else name, None
