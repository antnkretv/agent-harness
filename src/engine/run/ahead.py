"""What the inputs of a run already tell about its steps before the first one."""

import json
from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any, NotRequired, TypedDict, get_type_hints, is_typeddict

from core.config.effective import Config
from core.lib.mask import mask_json
from core.lib.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry import calls
from core.registry.declarations import Module, Owner
from core.registry.typecheck import problem, short

from ..context.rules import known_skill
from ..definition.expressions import is_expression, paths
from ..definition.places import Way
from ..definition.values import ExpressionError
from ..messages import msg
from .launch import Launch
from .scope import Scope, declaring
from .state import Run, Visit

_LOCAL = "local"
_CERTAIN = {"inputs", "settings", "workflow"}


# Узнать это после работы агента поздно: результат было бы некуда записать.
def check_steps(config: Config, workflow: Owner, launch: Launch, *, stage: str | None, attended: bool, source: str,
                agent: str | None) -> None:
    """Refuses a run some step of which certainly cannot be done."""
    run = Run("")
    run.workflow, run.stage, run.inputs, run.data, run.attended = workflow.id, stage, launch.inputs, launch.data, attended
    run.sources = dict.fromkeys(launch.given, "caller")
    scope = Scope(config, workflow, run)
    asked: dict[tuple[str, str], str] = {}
    for place, way, sure in _steps(scope, launch.skip):
        item = scope.step(place, way.item["id"])
        uses, step = item.get("uses", ""), f"{place}.{item['id']}"
        action, given = _action(item)
        module = config.active(action.partition(".")[0]) if action else None
        if action and sure and module is None:
            raise Refusal(INVALID, msg("step_needs_module", step, action, action.partition(".")[0]))
        if module and (wrong := _with_problem(module, action.partition(".")[2], given)):
            raise Refusal(INVALID, msg("step_with", step, action, wrong))
        if uses == "agent" and "procedure" in given and (procedure := _procedure(scope, place, given["procedure"])):
            asked.setdefault((procedure["from"], procedure["name"]), step)
        if uses == "agent" and "skill" in given and (skill := _rendered(scope, place, given["skill"])) and not known_skill(config, skill):
            raise Refusal(INVALID, msg("skill_unknown", step, skill))
        if uses != "agent" or source != _LOCAL:
            continue
        mode = given.get("mode") or config.values.at(("roles", given["role"], "mode"))
        if mode == "headless" or not attended:
            raise Refusal(INVALID, msg("headless_local", step))
    for (name, wanted), step in asked.items():
        _check_procedure(config, step, name, wanted, agent)


# Второе - идет ли шаг наверняка; шаг, который наверняка не идет, сюда не попадает.
def _steps(scope: Scope, skip: Collection[str]) -> Iterator[tuple[str, Way, bool]]:
    """Returns the steps a run may do."""
    places, single = scope.places, scope.run.stage
    for number, place in enumerate(places):
        name = place.item["id"]
        if single not in (None, name) or (single is None and (name in skip or scope.change(name).get("enabled") is False)):
            continue
        goes = True if single else _known(scope, place.item.get("if"), None)
        if goes is False:
            continue
        sure = bool(goes) and (single is not None or not _jumped(places, number))
        steps = scope.steps(name)
        for index, step in enumerate(steps):
            does = scope.step(name, step.item["id"]).get("enabled") is not False and _known(scope, step.item.get("if"), name)
            if does is not False:
                yield name, step, sure and bool(does) and not _jumped(steps, index)


def _action(item: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]]:
    """Returns the action of a module a step calls and its input."""
    uses, given = item.get("uses", ""), item.get("with", {})
    if uses == "wait":
        return given.get("action", ""), given.get("input", {})
    return (uses, given) if "." in uses else ("", given)


# Значение с выражением скажет запуск, остальное сверяется сразу.
def _with_problem(module: Module, action: str, given: Mapping[str, Any]) -> str | None:
    """Returns the first mismatch between a step and the input of its action."""
    hint: Any = short(module.actions[action]["in"], module.id) if action in module.actions else None
    if not is_typeddict(hint):
        return None
    known = {name: value for name, value in given.items() if "${{" not in json.dumps(value, ensure_ascii=False)}
    fields = {name: type_ if name in hint.__required_keys__ else NotRequired[type_]
              for name, type_ in get_type_hints(hint).items() if name in known or name not in given}
    unknown = next((name for name in given if name not in get_type_hints(hint)), None)
    return problem({**known, unknown: ""} if unknown else known, TypedDict(hint.__name__, fields))  # type: ignore[operator]


def _procedure(scope: Scope, place: str, given: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Returns the procedure of a step if the inputs of the run tell it."""
    found = _rendered(scope, place, given)
    return found if found and found.get("from") and found.get("name") else None


# Имя, которое даст только запуск, проверит шаг.
def _rendered(scope: Scope, place: str, given: Any) -> Any:
    """Returns a parameter of a step if the inputs of the run tell it."""
    try:
        return scope.render(given, scope.inside(Visit(place, 1)))
    except ExpressionError:
        return None


# Действие detect есть не у каждого модуля, чье расширение дает процедуру.
def _check_procedure(config: Config, step: str, name: str, procedure: str, agent: str | None) -> None:
    """Refuses a run whose procedure has no extension or whose extension does not find its product."""
    owner = declaring(config, name, procedure)
    if owner is None:
        for module in config.registry.release.modules.values():
            extension = config.registry.available(module).get(name)
            if extension and procedure in extension.data.get("procedures", {}):
                raise Refusal(INVALID, msg("procedure_off", step, procedure, name, name, module.id))
        raise Refusal(INVALID, msg("procedure_missing", step, procedure, name))
    if "detect" not in owner.actions:
        return
    result = mask_json(calls.invoke(config, owner, "detect", {"agent": agent, "procedure": procedure}), config.secret_values())
    if result["status"] == "error":
        raise Refusal(UNAVAILABLE, msg("procedure_unusable", step, owner.id, result["cause"]))
    if result["status"] == "failure" or not result["data"]["present"]:
        raise Refusal(INVALID, msg("procedure_unusable", step, owner.id, result.get("cause") or result["data"]["reason"]))


# None - скажет только запуск.
def _known(scope: Scope, condition: str | None, place: str | None) -> bool | None:
    """Returns a condition that only the inputs of the run decide."""
    if condition is None:
        return True
    taken = list(paths(condition))
    if any(path.root not in _CERTAIN and (path.root, path.name) != ("run", "attended") for path in taken):
        return None
    try:
        if place is None:
            return scope.holds(condition, scope.outside())
        given = scope.parameters(place)
        for path in taken:
            if path.root == "inputs" and is_expression(given.get(path.name)) and any(
                    inner.root not in _CERTAIN for inner in paths(given[path.name])):
                return None
        return scope.holds(condition, scope.inside(Visit(place, 1)))
    except ExpressionError:
        return None


def _jumped(ways: Sequence[Way], number: int) -> bool:
    """Tells whether a transition before an item may pass it by."""
    later = {way.item["id"] for way in ways[number + 1:]} | {"end", "fail"}
    return any(later & {*way.next, *way.on_failure, *way.skip} for way in ways[:number])
