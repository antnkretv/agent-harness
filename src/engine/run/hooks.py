"""Dispatcher of hook rules of the engine, modules and extensions."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.api.types import ApiError
from core.config import current as config
from core.config.effective import Config
from core.registry import calls, code
from core.registry.calls import acting_as
from core.registry.declarations import Extension, Owner, running

from ..api.types import HookIn, HookOut, RunView
from ..journal import machine
from ..journal.log import Draft, of_project, records_in
from ..messages import msg
from .gates import agent_of
from .live import Live, Warn, opened
from .walk import current

_WITHOUT_RUN = {"run-inputs", "human-command", "session-bind"}


# Расширений агентов бывает несколько, поэтому формат переводит то, которое назвала команда.
def answer(agent: str, event: str, payload: Mapping[str, Any], warn: Warn) -> tuple[str, int] | None:
    """Returns the answer to a hook in the format of its agent."""
    present = config.valid()
    extension = agent_of(present, agent)
    if extension is None or event not in {name for names in extension.data["capabilities"]["hooks"]["events"].values() for name in names}:
        return None
    call = {"agent": agent, "event": event, "payload": payload}
    decision = decide(present, _done(present, extension, "parse-hook", call), warn)
    if decision is None:
        return None
    reply = _done(present, extension, "render-hook", {"call": call, "decision": decision})
    return reply["stdout"], reply["exitCode"]


# Правила модулей и расширений идут первыми: отказ уже в журнале, когда движок считает одинаковые.
def decide(present: Config, event: HookIn, warn: Warn) -> HookOut | None:
    """Returns the decision of all rules about an event of an agent."""
    live = _led(present, event, warn)
    found: list[HookOut] = []
    token = current.set(live)
    try:
        engine, own = running().parts["engine"], running().declaration("engine/hooks.json", "module#/$defs/hooks")
        for owner in (*_owners(present), engine):
            declared = own if owner is engine else owner.data.get("hooks", {})
            for name, rule in declared.items():
                if rule["event"] != event["event"] or (live is None and not (owner is engine and name in _WITHOUT_RUN)):
                    continue
                decision = _asked(owner, name, event, live, warn)
                if decision is None:
                    continue
                found.append(decision)
                if decision["decision"] == "deny" and live:
                    live.emit(Draft("engine/hook.denied", {
                        "event": event["event"], "rule": f"{owner.id}/{name}", "reason": decision["reason"]}, *_step(live)))
    finally:
        current.reset(token)
    return _joined(found)


def _done(present: Config, extension: Extension, action: str, given: Mapping[str, Any]) -> Any:
    """Returns the result of an action of the agent."""
    result = calls.invoke(present, extension, action, given)
    if result["status"] != "success":
        raise ApiError(str(result.get("cause", f"{extension.id}: {result['status']}")))
    return result["data"]


# Сессия ведет запуск, пока его не взяла другая.
def _led(present: Config, event: HookIn, warn: Warn) -> Live | None:
    """Returns the unfinished run the session of an event leads."""
    name = machine.leads(event["session"])
    if name is None:
        return None
    journal = of_project(present, warn)
    with journal.reading() as group:
        records = records_in(group, name) if group else []
    if not records:
        return None
    live = opened(present, journal, records, warn)
    if live.run.ended:
        machine.release(event["session"])
        return None
    if live.run.sessions[-1:] != [event["session"]]:
        return None
    agent = agent_of(present, event["agent"])
    live.agent = agent.id if agent else None
    return live


def _owners(present: Config) -> list[Owner]:
    return [*present.enabled.values(), *(entry.extension for entry in present.entries)]


# Кода правила в выпуске еще может не быть. Ошибка чужого правила работу агента не останавливает.
def _asked(owner: Owner, name: str, event: HookIn, live: Live | None, warn: Warn) -> HookOut | None:
    """Asks a rule."""
    if not (Path(owner.code) / "hooks" / f"{name.replace('-', '_')}.py").is_file():
        return None
    try:
        with acting_as(owner.id):
            found: HookOut | None = code.function(owner, "hooks", name, "rule")(event, _view(live) if live else None)
        return found
    except Exception as error:
        if owner.kind == "part":
            raise
        warn(msg("rule_failed", f"{owner.id}/{name}", code.failure(error)))
        return None


def _step(live: Live) -> tuple[str | None, str | None]:
    run = live.run
    return run.visit.place if run.visit else None, run.step.step if run.step else None


# Отказ сильнее продолжения, продолжение - текста, текст - разрешения.
def _joined(found: list[HookOut]) -> HookOut | None:
    """Returns one decision for all rules."""
    for kind in ("deny", "continue"):
        if strong := next((decision for decision in found if decision["decision"] == kind), None):
            return strong
    texts = [decision["context"] for decision in found if decision["decision"] == "context"]
    return {"decision": "context", "context": "\n\n".join(texts)} if texts else next(iter(found), None)


def _view(live: Live) -> RunView:
    """Returns what a rule knows about the run."""
    place, step = _step(live)
    view: RunView = {"run": live.run.id, "state": live.run.status, "stage": place or "", "step": step or "", "inputs": live.run.inputs}
    found = live.run.step
    if found and found.attempt:
        view["attempt"] = found.attempt
    if found and found.input.get("procedure"):
        view["procedure"] = True
    return view
