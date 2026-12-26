"""Return of a run to the step whose result a new value changes."""

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from ..definition.values import ExpressionError, now
from ..journal.log import Draft
from .accept import entries
from .live import Live
from .scope import Scope
from .state import Return, Run, StepRun, Visit

Change = Callable[[Run], None]
"""Puts one new value into the state of a run."""


# changes - по пути выражения; before - состояние до них. Сравнивается каждый шаг с прежними остальными значениями.
def restarted(live: Live, before: Run, changes: Mapping[str, Change]) -> Draft | None:
    """Returns the event of a return, or nothing when every result is the same."""
    visit = before.visit
    if visit is None or not changes:
        return None
    order = live.scope.order(visit.place)
    time = now()   # время меняет сам запуск, новое значение в нем не виновато

    def scope(run: Run) -> Scope:
        return Scope(live.config, live.workflow, run, lambda: time)

    old, new = scope(before), scope(live.run)
    for step, (place, run) in sorted(_passed(visit, order).items(), key=lambda item: order.index(item[0])):
        here = _results(old, step, place, run)
        if _same(here, _results(new, step, place, run)):
            continue
        alone = []
        for name, change in changes.items():
            state = copy.deepcopy(before)
            change(state)
            if not _same(here, _results(scope(state), step, place, run)):
                alone.append(name)
        open_ = visit.open
        return Draft("engine/stage.restarted", {
            "to": step, "changed": alone or list(changes), **({"attempt": open_.attempt} if open_ and open_.attempt else {})},
            visit.place, open_.step if open_ else None, marks={"again": order[order.index(step):]})
    return None


# Шаг, который шел несколько раз, берут в последний раз. Переход назад сбрасывает шаг, к которому вернулись, и все после него.
def _passed(visit: Visit, order: Sequence[str]) -> dict[str, tuple[int, StepRun | None]]:
    """Returns the steps the run has passed, each with the number of steps before it and without a visit when left out."""
    found: dict[str, tuple[int, StepRun | None]] = {}
    place = 0
    for number, run in enumerate(visit.steps):
        target = run.to if isinstance(run, Return) else run.step
        if target not in order:
            continue
        here = order.index(target)
        if isinstance(run, Return):
            found = {name: value for name, value in found.items() if order.index(name) < here}
            place = here
            continue
        found |= {name: (number, None) for name in order[place:here]}
        if run.status == "skipped":
            found.pop(run.step, None)
        else:
            found[run.step] = (number, run)
        place = here + 1
        if run.to in order:
            place = order.index(run.to)
            if place <= here:
                found = {name: value for name, value in found.items() if order.index(name) < place}
    return found


def _results(scope: Scope, step: str, number: int, run: StepRun | None) -> dict[str, Any]:
    """Returns what the values of a run give a step: whether it goes, its parameters, its transition and its gates."""
    visit = scope.run.visit
    assert visit
    way, item = scope.way(visit.place, step), scope.step(visit.place, step)
    came, left = replace(visit, steps=visit.steps[:number]), replace(visit, steps=visit.steps[:number + 1])

    def value(count: Callable[[], Any]) -> Any:
        try:
            return count()
        except ExpressionError as error:
            return str(error)

    found: dict[str, Any] = {"if": value(lambda: scope.holds(item.get("if"), scope.inside(came, step)))}
    if run is None:
        return found
    found["with"] = value(lambda: scope.render(item.get("with", {}), scope.inside(came, step)))
    if run.status == "success":
        found["to"] = value(lambda: next((target for target, entry in zip(way.next, way.leads.get("switch", []), strict=False)
                                          if scope.holds(entry.get("if"), scope.inside(left))), None))
        found["gates"] = value(lambda: {gate: params for gate, params, _ in entries(scope, left, step) if params is not None})
    return found


# Гейт, которого не стало, сданную работу не меняет.
def _same(old: Mapping[str, Any], new: Mapping[str, Any]) -> bool:
    """Tells whether a step has the same result."""
    if any(old.get(name) != new.get(name) for name in ("if", "with", "to")):
        return False
    was, now = old.get("gates", {}), new.get("gates", {})
    if isinstance(now, str) or isinstance(was, str):
        return bool(was == now)
    return all(gate in was and was[gate] == params for gate, params in now.items())
