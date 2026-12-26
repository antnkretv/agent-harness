"""Steps the engine does itself: commands, gates, events, module actions and waiting."""

import os
from collections.abc import Mapping
from typing import Any

from core.config.programs import environment
from core.gates.formats import parse
from core.lib.mask import mask, mask_json
from core.lib.process import Late, execute
from core.registry import calls
from core.registry.declarations import Owner

from ..definition.values import seconds, since, text
from ..journal.declared import draft
from ..journal.log import Draft
from ..messages import msg
from .gates import judged, turned_on, verdict
from .limit import limited
from .live import Live
from .state import StepRun, summary

Result = dict[str, Any]
"""Result of a step the way a module action gives it, with the kind of its artifact."""


def perform(live: Live, place: str, item: Mapping[str, Any], step: StepRun) -> Result:
    """Does a step that is not an agent step."""
    given = step.input
    if step.uses == "shell":
        return _shell(live, place, item, given)
    if step.uses == "gate":
        return _gate(live, place, item, given)
    if step.uses == "emit":
        return _emit(live, place, item, given)
    if step.uses == "wait":
        return _wait(live, item, step)
    return called(live, step.uses, given, place, item["id"], item.get("timeout"))


# null в with - параметр не передан.
def called(live: Live, name: str, given: Mapping[str, Any], place: str, step: str, timeout: str | None) -> Result:
    """Calls a module action and writes the events it returns."""
    module_name, _, action = name.partition(".")
    module = live.config.active(module_name)
    owner = calls.provider(live.config, module, action) if module and action in module.actions else None
    if module is None or owner is None:
        return _error(msg("action_missing", name))
    result = invoked(live, owner, action, {key: value for key, value in given.items() if value is not None}, place, step,
                     timeout)
    artifact = module.actions[action].get("artifact")
    return result | ({"artifact": artifact} if artifact else {})


def invoked(live: Live, owner: Owner, action: str, data: Mapping[str, Any], place: str, step: str, timeout: str | None) -> Result:
    """Calls an action of its implementer and writes the events it returns."""
    attempt = live.run.step.attempt if live.run.step else None
    context = {"source": live.run.source, "run": live.run.id, "workflow": live.run.workflow, "stage": place, "step": step,
               "inputs": live.scope.inputs(place), **({"attempt": attempt} if attempt else {}),
               **({"agent": live.run.agent} if live.run.agent else {})}
    try:
        told = limited(timeout, lambda: calls.invoke(live.config, owner, action, data, context=context))
    except Late:
        return _error(msg("step_timeout", timeout))
    # Дальше из ответа собирают причину и находку: переписанное значение маска уже не узнает.
    result: Result = mask_json(told, live.config.secret_values())
    drafts = []
    for event in result.get("events", []):
        found, wrong = draft(live.config, event["type"], event["data"], place, step)
        if wrong:
            return _error(wrong)
        drafts.append(found)
    if drafts:
        output = result.get("data")
        live.emit(*drafts, model=output.get("model") if isinstance(output, dict) else None)
    return result


def _shell(live: Live, place: str, item: Mapping[str, Any], given: Mapping[str, Any]) -> Result:
    env = {name: text(value) for name, value in given.get("env", {}).items()}
    limit = seconds(item["timeout"]) if "timeout" in item else None
    done = execute(given["run"], cwd=str(live.workdir), env=environment(live.config, None, {**os.environ, **env}), timeout=limit)
    if done.timed_out:
        return _error(msg("step_timeout", item["timeout"]))
    # До разбора: находка хранит только хвост вывода, и обрезанное значение маска не узнает.
    output = mask(done.output, live.config.secret_values())
    found = parse(f"{live.run.workflow}.{place}/{item['id']}", given.get("format", "exit-code"), output, done.code, None,
                  root=live.workdir, directory=live.workdir)
    if verdict([found])["status"] == "success":
        return {"status": "success", "data": {"exitCode": done.code, "output": output}}
    return dict(found)


def _gate(live: Live, place: str, item: Mapping[str, Any], given: Mapping[str, Any]) -> Result:
    base = live.scope.base
    names = [given["id"]] if "id" in given else turned_on(live, None, base)
    wanted: dict[str, dict[str, Any]] = {name: {} for name in names if live.config.checks().get(name) != "off"}
    try:
        results = limited(item.get("timeout"), lambda: judged(live, wanted, base, base, {"stage": place, "step": item["id"]}))
    except Late:
        return _error(msg("step_timeout", item["timeout"]))
    if results:
        live.emit(*(Draft("engine/gate.finished", result, place, item["id"]) for result in results))
    return verdict(results)


def _emit(live: Live, place: str, item: Mapping[str, Any], given: Mapping[str, Any]) -> Result:
    found, wrong = draft(live.config, given["type"], given.get("data", {}), place, item["id"])
    if wrong:
        return _error(wrong)
    live.emit(found)
    return {"status": "success"}


# Ошибка опроса ждать не мешает: причину видно, пока не кончится срок. Находки действия - уже итог.
def _wait(live: Live, item: Mapping[str, Any], step: StepRun) -> Result:
    given, condition = step.input, item["with"].get("if")
    visit = live.run.visit
    assert visit is not None
    cause = None
    candidates: list[tuple[Any, str | None]]
    if "event" in given:
        candidates = [(data, None) for data in _events(live, step, given["event"])]
    else:
        result = called(live, given["action"], given.get("input") or {}, visit.place, step.step, item.get("timeout"))
        if result["status"] == "failure":
            return result
        cause = result.get("cause")
        candidates = [(result.get("data"), result.get("artifact"))] if result["status"] == "success" else []
    for data, artifact in candidates:
        if live.scope.holds(condition, live.scope.inside(visit, step.step, last=data)):
            return {"status": "success", "data": data} | ({"artifact": artifact} if artifact else {})
    if given.get("deadline") and since(step.began, given["deadline"]):
        text = msg("wait_late", given["deadline"], given.get("event") or given.get("action")) + (f": {cause}" if cause else "")
        return {"status": "failure", "findings": [
            {"ruleId": f"{live.run.workflow}.{visit.place}/{step.step}", "message": {"text": text}}]}
    return {"status": "pending"} | ({"cause": cause} if cause else {})


def _error(cause: str) -> Result:
    return {"status": "error", "cause": cause}


def _events(live: Live, step: StepRun, type_: str) -> list[dict[str, Any]]:
    """Returns the data of the events that came since a step began."""
    found: list[dict[str, Any]] = []
    for record in live.journal.whole(live.run.id):
        event = record.event
        if event["type"] == "engine/step.started" and event.get("step") == step.step:
            found = []
        elif event["type"] == type_:
            found.append(event["data"])
    return found
