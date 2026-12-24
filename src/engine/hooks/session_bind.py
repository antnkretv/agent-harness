"""Learns which session has called a command of a run."""

import re

from core.config import current

from ..api.types import HookIn, HookOut, RunView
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
        if call is None:
            continue
        leads, text = _taken(event, name, call, leads)
        if text:
            texts.append(text)
    return {"decision": "context", "context": "\n\n".join(texts)} if texts else None


def _taken(event: HookIn, name: str, call: machine.Waiting, leads: str | None) -> tuple[str | None, str | None]:
    """Tells the journal which session has made a call, returns the run the session leads now and a text for the agent."""
    config = current.valid()
    journal = of_project(config, warn)
    records = journal.whole(name)
    if not records:
        machine.called(name)
        return leads, None
    run, session, agent = Run(name, records), event["session"], agent_of(config, event["agent"])

    def tell(type_: str, **data: str) -> None:
        note(config, journal, run, warn, Draft(type_, {**data, "session": session}), agent.id if agent else None)

    if call["command"] != "run":
        machine.called(name)
        tell("engine/session.called", command=call["command"])
        return leads, None
    if leads not in (None, name) and machine.asked(session) != run.workflow:
        machine.called(name)
        if call["began"]:
            tell("engine/session.called", command="run")
        return leads, msg("session_elsewhere", name, leads, f"{skill_prefix(agent)}ah-{run.workflow}")
    # Пока о привязке узнают подписчики, хук могут оборвать: повтор события доведет ее до конца.
    machine.bind(session, name)
    if run.sessions[-1:] != [session]:
        tell("engine/session.bound")
    machine.called(name)
    return None if run.ended else name, None
