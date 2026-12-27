"""Way of a run over its places and steps up to an agent task, a human or the end."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from typing import Any

from core.lib.mask import mask_json
from core.lib.refusal import INVALID, Refusal
from core.registry.typecheck import problem

from ..context import step as context
from ..definition import data
from ..definition.places import Way
from ..definition.values import ExpressionError
from ..journal.log import Draft
from ..messages import msg
from .accept import assign, blocked
from .copy import branch_of
from .live import Live
from .state import Return, StepRun, Visit
from .steps import perform

_END, _FAIL = "end", "fail"
_NEEDED = ("run", "id", "type", "event", "action", "role", "prompt")

current: ContextVar[Live | None] = ContextVar("run", default=None)
"""Run whose step this process executes."""


class Headless(Exception):
    """Task the CLI of the agent does while nobody holds the run."""


@contextmanager
def leading(live: Live) -> Iterator[None]:
    """Marks a run as the one the code inside works for."""
    token = current.set(live)
    try:
        yield
    finally:
        current.reset(token)


# Каждый оборот читает состояние и делает одно: место, шаг или переход. Поэтому обрыв между событиями ничего не теряет.
def go(live: Live) -> None:
    """Executes places and steps while the run may go on."""
    # Задание ждет отчета, остальное спрашивают при каждом вызове.
    if live.run.status == "waiting" and live.run.step and live.run.step.attempt is None and not _step(live):
        return
    while live.run.status == "running" and (_place(live) if live.run.visit is None else _step(live)):
        pass


# Место или шаг, которых больше нет, запуск не меняют.
def refuse_lost(live: Live) -> None:
    """Refuses a run whose place or step the project has taken away."""
    run, places = live.run, live.scope.ids
    place = run.visit.place if run.visit else run.to or (run.left[0] if run.left else None)
    if place and place not in (*places, _END, _FAIL):
        raise Refusal(INVALID, msg("position_lost", run.id, place))
    if run.visit:
        if live.scope.stage(run.visit.place) is None:
            raise Refusal(INVALID, msg("position_lost", run.id, run.visit.place))
        last = run.visit.steps[-1] if run.visit.steps else None
        step = last.to if isinstance(last, Return) else (last.to or last.step) if last else None
        if step and step not in (*live.scope.order(run.visit.place), _END, _FAIL):
            raise Refusal(INVALID, msg("position_lost", run.id, f"{run.visit.place}.{step}"))


def position(live: Live) -> tuple[str | None, str | None]:
    """Returns the place and the step a run stands on."""
    run = live.run
    try:
        if run.visit is None:
            return run.to or _next_place(live)[0], None
        at, last = _at(live, run.visit)[0], run.visit.last
        if last and last.status in (None, "error") and last.to is None:
            return run.visit.place, at
    except ExpressionError:   # перехода нет: запуск стоит там, откуда не ушел
        if run.visit is None:
            return run.left[0] if run.left else None, None
        return run.visit.place, run.visit.last.step if run.visit.last else None
    # Шаги с ложным условием запуск уже прошел, а событий о них нет. Условие не посчитать - на этом шаге он и стоит.
    with suppress(ExpressionError):
        while (following := _passed_by(live, run.visit, at)) is not None:
            at = following
    return run.visit.place, at


# Пропуск закрывает то, что закрыло бы место.
def skip_place(live: Live, place: str, by: str, reason: str) -> None:
    """Leaves out a place."""
    writes = live.scope.part(place, "writes") if by != "config" else {}
    closed = {name: None for name, value in writes.items() if value is None}
    live.emit(Draft("engine/stage.skipped", {"by": by, "reason": reason, **live.versioned(closed)}, place))


# Отчет CLI сдает сама, поэтому здесь смотрят, что стало с заданием.
def settle(live: Live, result: Mapping[str, Any]) -> None:
    """Judges how the CLI of the agent ended."""
    visit, step = live.run.visit, live.run.step
    if visit is None or step is None or step.uses != "agent" or live.run.ended or step.attempt is None:
        return
    # Запуск остановил хук, а CLI уже закончил: после resume задание получит новый.
    if live.run.blocked:
        live.emit(Draft("engine/step.failed", {"status": "error", "cause": live.run.reason}, visit.place, step.step))
        return
    if result["status"] == "success":
        result = {"status": "error", "cause": msg("agent_no_report", step.attempt)}
    if _retried(live, visit, live.scope.step(visit.place, step.step), step, result):
        step.attempt = step.waiting = None
    else:
        _close(live, visit, step, result)


def _step(live: Live) -> bool:
    """Goes to the next step of a place and does it."""
    visit, scope = live.run.visit, live.scope
    assert visit
    try:
        if visit.open:
            if live.brief and _long(live, visit, scope.step(visit.place, visit.open.step)):
                return False
            return _go_on(live, visit, visit.open)
        if live.only:
            return False
        at, via = _at(live, visit)
        if via:
            assert visit.last
            live.emit(Draft("engine/step.branched", {"to": at, "via": via}, visit.place, visit.last.step))
            return True
        while (following := _passed_by(live, visit, at)) is not None:
            at = following
        if at not in (_END, _FAIL):
            item = scope.step(visit.place, at)
            if live.brief and _long(live, visit, item):
                return False
            return _enter(live, visit, item)
    except ExpressionError as error:
        live.emit(blocked(live, "error", f"{visit.place}: {error}", visit.place))
        return False
    return _leave(live, visit, at)


def _place(live: Live) -> bool:
    """Enters the next place."""
    run, scope = live.run, live.scope
    try:
        place, via = (run.to, None) if run.to else _next_place(live)
    except ExpressionError as error:
        assert run.left
        live.emit(blocked(live, "error", f"{run.left[0]}: {error}", run.left[0]))
        return False
    if place is None:   # место упало, и идти некуда
        assert run.left
        live.emit(Draft("engine/run.failed", {"reason": run.failure or run.left[0]}))
        return False
    if via:
        assert run.left
        live.emit(Draft("engine/step.branched", {"to": place, "via": via[0]}, run.left[0], marks={"reset": via[1]}))
        return True
    if place in (_END, _FAIL):
        _finish(live, place)
        return False
    item = scope.place(place)
    try:
        if run.stage is None:
            if scope.change(place).get("enabled") is False:
                skip_place(live, place, "config", f"workflows.{run.workflow}.stages.{place}.enabled")
                return True
            if place in run.skip:
                skip_place(live, place, "flag", place)
                return True
            if not scope.holds(item.get("if"), scope.outside()):
                skip_place(live, place, "condition", item["if"])
                return True
        limit = scope.limit(scope.change(place).get("maxIterations", item.get("maxIterations")), scope.outside())
        if limit is not None and run.counted[place] >= limit:
            why = f": {run.causes[place]}" if place in run.causes else ""
            live.emit(blocked(live, "maxIterations", msg("place_limit", place, run.counted[place]) + why, place))
            return False
        scope.inputs(place)
    except ExpressionError as error:
        live.emit(blocked(live, "error", f"{place}: {error}", place))
        return False
    reads = scope.part(place, "reads")
    empty = next((name for name, need in reads.items() if need == "required" and run.data.get(name) in (None, "")), None)
    if empty:
        live.emit(blocked(live, "error", msg("data_empty", place, empty), place))
        return False
    versions = {name: run.versions[name] for name in reads if name in run.versions}
    live.emit(Draft("engine/stage.started", {"iteration": run.entries[place] + 1, **({"reads": versions} if versions else {})}, place))
    return True


# None - упавшее место никуда не ведет. Второе - переход, который надо записать, и начинать ли счет заново.
def _next_place(live: Live) -> tuple[str | None, tuple[str, bool] | None]:
    """Returns where the run goes from the place it has left."""
    run, scope = live.run, live.scope
    if run.stage is not None:
        return (run.stage, None) if run.left is None else ((None, None) if run.left[1] == "failure" else (_END, None))
    if run.left is None:
        return scope.places[0].item["id"], None
    place, outcome = run.left
    way, following = _way(scope.places, place)
    if outcome == "failure":
        given = way.item.get("onFailure", [])
        ways: list[Mapping[str, Any]] = [{}] if isinstance(given, str) else given
        for target, found in zip(way.on_failure, ways, strict=True):
            if scope.holds(found.get("if"), scope.outside()):
                return target, ("onFailure", bool(found.get("resetIterations")))
        return None, None
    targets = way.skip if outcome == "skipped" else way.next
    return (targets[0], ("next", False)) if targets and targets[0] != following else (following, None)


# Второе - переход, который надо записать.
def _at(live: Live, visit: Visit) -> tuple[str, str | None]:
    """Returns the step a place goes on with."""
    steps = live.scope.steps(visit.place)
    last = visit.steps[-1] if visit.steps else None
    if last is None:
        return steps[0].item["id"], None
    if isinstance(last, Return):
        return last.to, None
    if last.to:
        return last.to, None
    if last.status in (None, "error"):
        return last.step, None
    way, following = _way(steps, last.step)
    if last.status == "failure":
        return (way.on_failure[0], "onFailure") if way.on_failure else (_FAIL, None)
    if last.status == "skipped":
        return way.passed, None
    return _transition(live, visit, way) or (following, None)


# None - шаг идет, или это конец места.
def _passed_by(live: Live, visit: Visit, at: str) -> str | None:
    """Returns the step after one that does not go."""
    if at in (_END, _FAIL):
        return None
    item = live.scope.step(visit.place, at)
    goes = item.get("enabled") is not False and live.scope.holds(item.get("if"), live.scope.inside(visit, at))
    return None if goes else live.scope.way(visit.place, at).passed


def _retried(live: Live, visit: Visit, item: Mapping[str, Any], step: StepRun, result: Mapping[str, Any]) -> bool:
    """Tells whether a step that could not be done is tried again."""
    if result["status"] != "error" or step.retries >= item.get("retry", 0):
        return False
    live.emit(Draft("engine/step.retried", {"retry": step.retries + 1, "cause": result["cause"]}, visit.place, step.step))
    return True


def _close(live: Live, visit: Visit, step: StepRun, result: Mapping[str, Any]) -> bool:
    """Writes the result of a step."""
    place, name, status = visit.place, step.step, result["status"]
    marks = {"standing": branch_of(live.workdir)}
    if status == "pending":
        cause = result.get("cause")
        if step.waiting is None or step.waiting.get("cause") != cause:
            live.emit(Draft("engine/step.waiting", {**({"event": step.input["event"]} if "event" in step.input else {}),
                                                    **({"cause": cause} if cause else {})}, place, name))
        return False
    if status == "success":
        output = result.get("data")
        artifact = {"artifact": result["artifact"]} if "artifact" in result and output else {}
        live.emit(Draft("engine/step.finished", {**({"output": output} if output is not None else {}), **artifact}, place, name, marks))
        return True
    if status == "failure":
        live.emit(Draft("engine/step.failed", {"status": "failure", "findings": result["findings"]}, place, name, marks))
        return True
    live.emit(Draft("engine/step.failed", {"status": "error", "cause": result["cause"]}, place, name, marks),
              blocked(live, "error", f"{place}.{name}: {result['cause']}", place, name))
    return False


# Шаг агента в сессии - только выдача задания, но дифф его головы бывает в сети. Без человека шаг исполняет CLI агента.
def _long(live: Live, visit: Visit, item: Mapping[str, Any]) -> bool:
    """Tells whether a step may take long."""
    uses = item.get("uses")
    if uses == "agent":
        return not live.run.attended or bool(live.scope.render(item["with"].get("head"), live.scope.inside(visit, item["id"])))
    return uses not in (None, "emit") and not (uses == "wait" and "event" in item["with"])


# fresh - шаг начал этот процесс; иначе он ждет или его оборвали.
def _go_on(live: Live, visit: Visit, step: StepRun, fresh: bool = False) -> bool:
    """Goes on with a step that is not finished."""
    item = live.scope.step(visit.place, step.step)
    # Параметр самого движка обязателен, а выражение дало null.
    empty = next((name for name in _NEEDED if name in step.input and step.input[name] is None), None) if "." not in step.uses else None
    if empty:
        return _close(live, visit, step, {"status": "error", "cause": msg("step_value_none", empty)})
    if step.uses == "agent":
        return _agent(live, visit, item, step)
    if not fresh and step.hidden:
        step.input = _given(live, visit, item)
    if not fresh and step.waiting is None:
        step = _start(live, visit.place, step.step, step.uses, step.iteration, step.input)
    while True:
        try:
            result = perform(live, visit.place, item, step)
        except ExpressionError as error:
            result = {"status": "error", "cause": str(error)}
        live.stand()
        if not _retried(live, visit, item, step, result):
            return _close(live, visit, step, result)


def _enter(live: Live, visit: Visit, item: Mapping[str, Any]) -> bool:
    """Starts a step."""
    run, scope, name = live.run, live.scope, item["id"]
    roots = scope.inside(visit, name)
    iteration, repeated = visit.next_iteration(name)
    limit = scope.limit(item.get("maxIterations"), roots)
    if not repeated and limit is not None and visit.counted[name] >= limit:
        live.emit(blocked(live, "maxIterations", _step_limit(live, visit, name, visit.counted[name]), visit.place, name))
        return False
    if "uses" not in item:
        way, following = _way(scope.steps(visit.place), name)
        to, via = _transition(live, visit, way) or (following, "switch")
        live.emit(Draft("engine/step.branched", {"to": to, "via": via}, visit.place, name))
        return True
    step = _start(live, visit.place, name, item["uses"], iteration, _given(live, visit, item))
    return _go_on(live, visit, step, fresh=True)


def _leave(live: Live, visit: Visit, how: str) -> bool:
    """Ends a place with the data it writes."""
    run, scope, place = live.run, live.scope, visit.place
    given = live.journal.given(run.id)
    writes: dict[str, Any] = {}
    try:
        roots = scope.inside(visit, how if how == _END else None)
        for name, value in scope.part(place, "writes").items():
            writes[name] = given.get(name) if value is None else scope.render(value, roots)
            wrong = writes[name] is not None and problem(writes[name], data.hint(live.workflow, scope.data[name]), name)
            if wrong:
                raise ExpressionError(wrong)
    except ExpressionError as error:
        live.emit(blocked(live, "error", f"{place}.writes: {error}", place))
        return False
    branch = run.branch
    if how == _END:
        live.emit(Draft("engine/stage.finished", live.versioned(writes), place))
    else:
        failed = next((step for step in reversed(visit.steps) if isinstance(step, StepRun) and step.status == "failure"), visit.last)
        assert failed
        reason = failed.cause or msg("step_fail", f"{place}.{failed.step}")
        if kind := scope.kind_name("failure"):
            writes[kind] = {"place": place, "step": failed.step, "reason": reason}
        live.emit(Draft("engine/stage.failed", {"step": failed.step, "reason": reason, **live.versioned(writes)}, place))
    if run.branch != branch:
        live.move()
    return True


def _finish(live: Live, how: str) -> None:
    """Ends the run."""
    if how == _FAIL:
        live.emit(Draft("engine/run.failed", {"reason": live.run.failure or how}))
        return
    outputs = live.workflow.data.get("outputs", {}) if live.run.stage is None else {}
    try:
        found = live.scope.render(outputs, live.scope.outside())
    except ExpressionError as error:
        live.emit(blocked(live, "error", f"outputs: {error}", None))
        return
    live.emit(Draft("engine/run.finished", {"output": found} if outputs else {}))


def _way(ways: Sequence[Way], name: str) -> tuple[Way, str]:
    """Returns a place or a step with what stands after it."""
    ids = [way.item["id"] for way in ways]
    number = ids.index(name)
    return ways[number], [*ids[1:], _END][number]


def _transition(live: Live, visit: Visit, way: Way) -> tuple[str, str] | None:
    """Returns the transition of a step that has succeeded."""
    if "next" in way.leads:
        return way.next[0], "next"
    roots = live.scope.inside(visit)
    for target, found in zip(way.next, way.leads.get("switch", []), strict=False):
        if live.scope.holds(found.get("if"), roots):
            return target, "switch"
    return None


def _agent(live: Live, visit: Visit, item: Mapping[str, Any], step: StepRun) -> bool:
    """Gives an agent its task, or runs the CLI of the agent."""
    if step.attempt is None:
        limit = live.scope.limit(item.get("maxIterations"), live.scope.inside(visit, step.step))
        if limit is not None and visit.counted[step.step] > limit:
            live.emit(blocked(live, "maxIterations", _step_limit(live, visit, step.step, limit), visit.place, step.step))
            return False
        try:
            patch = context.patch(live, step)
        except Refusal as error:
            result = {"status": "error", "cause": str(error)}
            return _retried(live, visit, item, step, result) or _close(live, visit, step, result)
        assign(live, patch)
    if step.mode != "headless" or live.only:
        return False
    raise Headless


# После упавшего шага другие могли пройти.
def _step_limit(live: Live, visit: Visit, step: str, visits: int) -> str:
    """Returns why a step may not begin again, with the last failure or rejection in the place."""
    failed = (item.cause for item in reversed(visit.steps) if isinstance(item, StepRun) and item.status == "failure")
    cause = live.run.rejected.message if live.run.rejected else next(failed, None)
    return msg("step_limit", f"{visit.place}.{step}", visits) + (f": {cause}" if cause else "")


# Условие шага wait считают при каждом опросе.
def _given(live: Live, visit: Visit, item: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the computed parameters of a step."""
    found: dict[str, Any] = live.scope.render(
        {key: value for key, value in item.get("with", {}).items() if (item["uses"], key) != ("wait", "if")},
        live.scope.inside(visit, item["id"]))
    return found


# Журнал закрывает секрет, а шагу нужно само значение.
def _start(live: Live, place: str, step: str, uses: str, iteration: int, given: dict[str, Any]) -> StepRun:
    """Writes the start of a step."""
    hidden = mask_json(given, live.config.secret_values()) != given
    live.emit(Draft("engine/step.started", {"uses": uses, "iteration": iteration, **({"input": given} if given else {})}, place, step,
                    marks={"hidden": True} if hidden else {}))
    found = live.run.step
    assert found
    found.input = given
    return found
