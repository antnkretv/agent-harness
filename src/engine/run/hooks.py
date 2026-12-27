"""Dispatcher of hook rules of the engine, modules and extensions."""

import os
from collections.abc import Mapping
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any

from core.api.types import ApiError
from core.config import current as config
from core.config.effective import Config
from core.lib.mask import mask
from core.lib.refusal import Refusal
from core.registry import calls, code
from core.registry.calls import acting_as
from core.registry.declarations import Extension, Owner, running

from ..api.types import HookCall, HookIn, HookOut, HookReply, RenderHookIn, RunView
from ..journal import machine
from ..journal.log import Draft, Warn, of_project
from ..messages import msg
from .gates import abilities, agent_of
from .live import Live, note
from .lock import held
from .service import Service
from .state import Run
from .walk import current

_WITHOUT_RUN = {"run-inputs", "human-command", "session-bind"}
_WAIT = 10
"""Seconds a start of a subagent waits for the starts before it."""


# Расширений агентов бывает несколько, поэтому формат переводит то, которое назвала команда.
def answer(agent: str, event: str, payload: Mapping[str, Any], warn: Warn) -> tuple[str, int] | None:
    """Returns the answer to a hook in the format of its agent."""
    present = config.valid()
    extension = agent_of(present, agent)
    if extension is None or event not in {name for names in abilities(extension)["hooks"]["events"].values() for name in names}:
        return None
    call: HookCall = {"agent": agent, "event": event, "payload": dict(payload)}
    common: HookIn = _done(present, extension, "parse-hook", call)
    _bind(present, common, warn)
    with _in_turn(present, common):
        decision = decide(present, common, warn)
    if decision is None:
        return None
    given: RenderHookIn = {"call": call, "decision": decision}
    reply: HookReply = _done(present, extension, "render-hook", given)
    return reply["stdout"], reply["exitCode"]


# Правила модулей и расширений идут первыми: отказ уже в журнале, когда движок считает одинаковые.
def decide(present: Config, event: HookIn, warn: Warn) -> HookOut | None:
    """Returns the decision of all rules about an event of an agent."""
    run, live = _led(present, event, warn)
    view = _view(run) if run else None
    found: list[HookOut] = []
    denied: list[Draft] = []
    token = current.set(live)
    try:
        engine, own = running().parts["engine"], running().declaration("engine/hooks.json", "module#/$defs/hooks")
        for owner in (*_owners(present), *_parts(live), engine):
            if owner is engine and live and denied:
                # Одной группой: одинаковый отказ узнают по всем правилам, которые отклонили вызов.
                live.emit(*(draft._replace(marks={"more": True}) for draft in denied[:-1]), denied[-1])
            # Сообщение, которое отклонило правило проекта, командой и ответом человека не становится.
            if owner is engine and event["event"] == "prompt.submit" and any(item["decision"] == "deny" for item in found):
                break
            declared = own if owner is engine else owner.data.get("hooks", {})
            for name, rule in declared.items():
                if rule["event"] != event["event"] or (live is None and not (owner is engine and name in _WITHOUT_RUN)):
                    continue
                decision = _asked(present, owner, name, event, view, warn)
                if decision is None:
                    continue
                found.append(decision)
                if decision["decision"] == "deny" and live:
                    draft = Draft("engine/hook.denied", {
                        "event": event["event"], "rule": f"{owner.id}/{name}", "reason": decision["reason"]}, *live.run.at)
                    if owner is engine:
                        live.emit(draft)
                    else:
                        denied.append(draft)
    finally:
        current.reset(token)
    return _joined(found)


def _done(present: Config, extension: Extension, action: str, given: Mapping[str, Any]) -> Any:
    """Returns the result of an action of the agent."""
    result = calls.invoke(present, extension, action, given)
    if result["status"] != "success":
        raise ApiError(str(result.get("cause", f"{extension.id}: {result['status']}")))
    return result["data"]


# CLI агента не зовет ah workflow run, его задание называет переменная. Ее наследует и агент, которого он запустит, поэтому запуск
# берет первая сессия задания.
def _bind(present: Config, event: HookIn, warn: Warn) -> None:
    """Gives a run to the session of the CLI that does its task."""
    attempt, session = os.environ.get(machine.ATTEMPT_ENV), event["session"]
    if attempt is None or machine.leads(session):
        return
    try:
        name = Service(present, warn).of_attempt(attempt)
    except Refusal:   # вложенный агент работает в другом проекте
        return
    journal, agent = of_project(present, warn), agent_of(present, event["agent"])

    def free(run: Run) -> bool:
        return run.status == "waiting" and run.step is not None and run.step.attempt == attempt and run.step.session is None

    run = Run(name, journal.whole(name))
    if free(run):
        note(present, journal, run, warn, Draft("engine/session.bound", {"session": session}), agent.id if agent else None, free)
        run = Run(name, journal.whole(name))
    if run.step and run.step.session == session:
        machine.bind(session, name)


# Правило модуля считает работающих субагентов, а их старт пишет правило движка: старты одной пачки идут по одному.
# Блокировка своя: блокировку запуска весь шаг агента без сессии держит процесс, который его ведет.
def _in_turn(present: Config, event: HookIn) -> AbstractContextManager[None]:
    """Holds the other starts of subagents of a run."""
    run = machine.leads(event["session"]) if event["event"] == "subagent.start" else None
    return held(present.project, f"{run}.subagents", _WAIT) if run else nullcontext()


# Сессия ведет запуск, пока его не взяла другая. Без файлов workflow второго значения нет, но запуск у сессии прежний: команда
# человека не должна уйти чужому.
def _led(present: Config, event: HookIn, warn: Warn) -> tuple[Run | None, Live | None]:
    """Returns the unfinished run the session of an event leads and the same run with its files."""
    name = machine.leads(event["session"])
    if name is None:
        return None, None
    journal = of_project(present, warn)
    records = journal.whole(name)
    if not records:
        return None, None
    run = Run(name, records)
    if run.ended:
        machine.release(event["session"])
        return None, None
    if run.sessions[-1:] != [event["session"]]:
        return None, None
    try:
        live = Live(present, journal, run, warn)
    except Refusal as refusal:   # workflow запуска в проекте больше нет: работать агенту это не мешает
        warn(str(refusal))
        return run, None
    agent = agent_of(present, event["agent"])
    live.agent = agent.id if agent else None
    return run, live


def _view(run: Run) -> RunView:
    """Returns what a rule knows about the run."""
    place, step = run.at
    view: RunView = {"run": run.id, "state": run.status, "stage": place or "", "step": step or "", "inputs": run.inputs}
    found = run.step
    if found and found.attempt:
        view["attempt"] = found.attempt
    if found and found.input.get("procedure"):
        view["procedure"] = True
    return view


def _owners(present: Config) -> list[Owner]:
    return [*present.enabled.values(), *(entry.extension for entry in present.entries)]


# Правила этапа действуют, пока запуск стоит на его месте.
def _parts(live: Live | None) -> list[Owner]:
    """Returns the workflow of a run and the stage it stands on."""
    if live is None:
        return []
    stage = live.scope.stage(live.run.visit.place) if live.run.visit else None
    return [live.scope.workflow, *([stage] if stage else [])]


# Кода правила в выпуске еще может не быть. Ошибка чужого правила работу агента не останавливает.
def _asked(present: Config, owner: Owner, name: str, event: HookIn, run: RunView | None, warn: Warn) -> HookOut | None:
    """Asks a rule."""
    if not (Path(owner.code) / "hooks" / f"{name.replace('-', '_')}.py").is_file():
        return None
    try:
        with acting_as(owner.id):
            found: HookOut | None = code.function(owner, "hooks", name, "rule")(event, run)
        return found
    except Exception as error:
        if owner.kind == "part":
            raise
        warn(mask(msg("rule_failed", f"{owner.id}/{name}", code.failure(error)), present.secret_values()))
        return None


# Отказ сильнее продолжения, продолжение - текста, текст - разрешения.
def _joined(found: list[HookOut]) -> HookOut | None:
    """Returns one decision for all rules."""
    for kind in ("deny", "continue"):
        if strong := next((decision for decision in found if decision["decision"] == kind), None):
            return strong
    texts = [decision["context"] for decision in found if decision["decision"] == "context"]
    return {"decision": "context", "context": "\n\n".join(texts)} if texts else next(iter(found), None)
