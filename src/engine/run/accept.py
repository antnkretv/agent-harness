"""Tasks of agent steps and the acceptance of their reports."""

import hashlib
import json
import os
import shlex
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from typing import Any

from core.api.types import GateResult
from core.context import git
from core.lib.mask import mask_json
from core.registry import calls

from ..api.types import Requirement, RoleMode, RoleServersIn, RunIn
from ..context import step as context
from ..definition.values import ExpressionError
from ..journal.log import Draft, new_id
from ..journal.machine import ATTEMPT_ENV
from ..messages import msg
from .copy import head_of
from .gates import agent_of, judged, new_findings, steady, turned_on, unseen, verdict
from .live import Live
from .scope import Scope
from .state import StepRun, Visit, reported, summary
from .steps import invoked


def mode_of(live: Live, given: Mapping[str, Any]) -> RoleMode:
    """Returns who does the task of a step."""
    found: RoleMode = given.get("mode") or live.config.values.at(("roles", given["role"], "mode")) or "session"
    return found if live.run.attended else "headless"


def assign(live: Live, patch: str | None) -> None:
    """Gives the current agent step a task."""
    visit, step = live.run.visit, live.run.step
    assert visit and step
    attempt, mode = new_id(), mode_of(live, step.input)
    old = live.run.rejected
    findings = old.message if old and old.step == f"{visit.place}.{step.step}" else None
    given = context.given(live, visit, step, attempt, mode)
    text = context.text(live, step, given, findings, patch)
    live.emit(Draft("engine/agent.task.assigned", {
        "attempt": attempt, "role": given["role"], "mode": mode, "prompt": step.input["prompt"], "text": live.keep(text),
        "head": step.head or head_of(live.workdir)}, visit.place, step.step),
        Draft("engine/step.waiting", {"attempt": attempt}, visit.place, step.step))


# CLI агента сдает отчет сам, командой ah workflow report.
def headless(live: Live) -> dict[str, Any]:
    """Runs the CLI of the agent for the current task."""
    visit, step, agent = live.run.visit, live.run.step, agent_of(live.config, live.run.agent)
    assert visit and step
    if agent is None:
        return {"status": "error", "cause": msg("agent_unknown")}
    role = step.input["role"]
    asked: RoleServersIn = {"role": role}
    servers = [name for result in calls.call_each(live.config, "role-servers", asked).values()
               if result["status"] == "success" for name in result["data"]]
    timeout = live.scope.step(visit.place, step.step).get("timeout")
    data: RunIn = {"role": role, "prompt": live.journal.text(step.text) or "", "attempt": step.attempt or "", "servers": servers}
    os.environ[ATTEMPT_ENV] = data["attempt"]
    try:
        return invoked(live, agent, "run", data, visit.place, step.step, timeout)
    finally:
        del os.environ[ATTEMPT_ENV]


# Негодный отчет сюда не доходит: его форму сверяет команда.
def receive(live: Live, report: Mapping[str, Any]) -> None:
    """Runs the acceptance of a report and writes its outcome."""
    run, visit, step = live.run, live.run.visit, live.run.step
    assert visit and step
    place, name = visit.place, step.step
    output = {**{key: value for key, value in report.items() if key not in ("attempt", "data")}, **report.get("data", {})}
    requirements = reported(run.requirements, output)
    skipped, results = _judge(live, visit, step, report, requirements)
    drafts = [*skipped, *(Draft("engine/gate.finished", result, place, name) for result in results)]
    outcome = verdict(results)
    if outcome["status"] == "error":
        live.emit(*drafts, blocked(live, "error", outcome["cause"], place, name))
        return
    if outcome["status"] == "failure":
        gate = next(result["gate"] for result in results if new_findings(result))
        reject(live, gate, _told(results), report, drafts)
        return
    known = {item["id"] for item in run.requirements}
    added = [Draft("engine/requirement.added", {"number": item["id"], "text": item["text"], "quote": item["quote"]}, place, name)
             for item in requirements if item["id"] not in known]
    live.emit(*drafts, Draft("engine/agent.report.accepted", {"attempt": step.attempt}, place, name), *added,
              Draft("engine/step.finished", {"output": output}, place, name))


def reject(live: Live, gate: str, message: str, report: Mapping[str, Any], before: Sequence[Draft] = ()) -> None:
    """Writes a rejected report and blocks the run when its finding comes again without a change."""
    visit, step = live.run.visit, live.run.step
    assert visit and step
    live.rejected = True
    # До записи в строку: в ней перевод строки и кавычка секрета выглядят иначе, и маска его не узнает.
    body = json.dumps(mask_json(report, live.config.secret_values()), ensure_ascii=False, sort_keys=True)
    # Отклоненный отчет лежит по хешу, а предложения из него нужны и человеку, и следующей команде.
    proposed = [{key: item[key] for key in ("id", "propose") if key in item} for item in report.get("requirements") or [] if "text" not in item]
    state = _hash(git.git(live.workdir, "rev-parse", "HEAD"), git.git(live.workdir, "diff", "HEAD"), *_untracked(live),
                  json.dumps({**report, "attempt": ""}, ensure_ascii=False, sort_keys=True))
    live.emit(*before, Draft("engine/agent.report.rejected", {
        "gate": gate, "message": message, "report": live.keep(body), "attempt": step.attempt}, visit.place, step.step,
        marks={"finding": _hash(gate, steady(message)), "state": state, "requirements": mask_json(proposed, live.config.secret_values())}))
    old = live.run.rejected
    if old and old.count >= live.scope.engine_limit("sameFinding"):
        live.emit(blocked(live, "sameFinding", msg("same_finding", old.count, message), visit.place, step.step))


def blocked(live: Live, cause: str, reason: str, place: str | None, step: str | None = None) -> Draft:
    """Returns the event of a run that only a human leads on."""
    run = live.run
    return Draft("engine/run.blocked", {
        "cause": cause, "reason": " ".join(reason.split()),
        "resume": f"ah workflow resume --id {run.id}" if run.source == "local" else _anew(live, place),
        **({"change": run.change} if run.change is not None else {})}, place, step)


# params - посчитанные, None - гейт не идет.
def entries(scope: Scope, visit: Visit, step: str) -> Iterator[tuple[str, dict[str, Any] | None, str | None]]:
    """Returns the acceptance of a step: a gate or checks, its parameters and the condition that turned it off."""
    roots = scope.inside(visit)
    for entry in scope.way(visit.place, step).item.get("acceptance", []):
        gate, condition, params = (entry, None, {}) if isinstance(entry, str) else (
            entry["gate"], entry.get("if"), entry.get("params", {}))
        if scope.holds(condition, roots):
            yield gate, scope.render(params, roots), None
        else:
            yield gate, None, condition


def _judge(live: Live, visit: Visit, step: StepRun, report: Mapping[str, Any],
           requirements: Sequence[Requirement]) -> tuple[list[Draft], list[GateResult]]:
    """Runs the gates of the acceptance and returns events of the ones that do not run."""
    place, name = visit.place, step.step
    whole = step.input.get("diff") == "change"
    base = step.input.get("base") or live.scope.base
    skipped: list[Draft] = []
    wanted: dict[str, dict[str, Any]] = {}
    named: set[str] = set()
    checks = live.config.checks()

    def skip(**fields: Any) -> None:
        skipped.append(Draft("engine/gate.skipped", {"stage": place, "step": name, **fields}, place, name))

    # Гейт смотрит на отчет, поэтому условия видят шаги до него.
    for gate, params, condition in entries(live.scope, visit, name):
        if params is None:
            skip(by="condition", gate=gate, reason=condition)
        elif gate == "checks":
            wanted = {**dict.fromkeys(turned_on(live, None if whole else (place, f"{place}.{name}"), base), {}), **wanted}
        elif checks.get(gate) != "off":
            wanted[gate] = params
            named.add(gate)
    sources = {}
    for gate in list(wanted):
        missing, source = unseen(live, gate)
        if missing and source is None:
            agent = agent_of(live.config, live.run.agent)
            del wanted[gate]
            reason = msg("gate_unseen", ", ".join(missing)) if live.run.sessions or not live.run.attended else msg("hooks_silent")
            skip(by="agent", gate=gate, agent=agent.id if agent else "", missing=missing, reason=reason)
        elif source:
            sources[gate] = source
    task = context.task_text(live)
    given = {"stage": place, "step": name, "report": dict(report), "requirements": list(requirements),
             **({"task": task} if task is not None else {})}
    results = []
    paths = step.input.get("paths") or None
    for gate, params in wanted.items():
        results += judged(live, {gate: params}, base if whole else step.head or base, base,
                          given | ({"source": sources[gate]} if gate in sources else {}), paths if gate in named else None)
    return skipped, results


def _told(results: Sequence[GateResult]) -> str:
    """Returns what a report has to be corrected for."""
    return "\n".join(f"- {result['gate']}: {summary(found)}" for result in results if (found := new_findings(result)))


def _hash(*parts: str | None) -> str:
    return hashlib.sha256("\0".join(part or "" for part in parts).encode()).hexdigest()


def _untracked(live: Live) -> list[str]:
    """Returns the files git does not track with their contents."""
    found = []
    for path in filter(None, (git.git(live.workdir, "ls-files", "--others", "--exclude-standard", "-z") or "").split("\0")):
        file = live.workdir / path
        found += [path, hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else ""]
    return found


# Журнал задания на машину не попадает, и resume там нечего продолжать. Влитое новым запуском не повторить: оставшиеся
# места идут по одному. Без их обязательных данных, как у ответа в чужом влитом PR, остается новый запуск.
def _anew(live: Live, place: str | None) -> str:
    """Returns the commands that lead the run of a job on without its journal."""
    run, scope = live.run, live.scope
    written = _written(live)
    data = {**run.data, **written}
    if run.merged and run.stage is None and place in scope.ids:
        with suppress(ExpressionError):
            names = list(_ahead(scope, place))
            if all(data.get(key) not in (None, "") for name in names for key, need in scope.part(name, "reads").items() if need == "required"):
                return f"; {msg('run_then')}: ".join(
                    _command(run.workflow, name, {**scope.inputs(name), **{key: data.get(key) for key in scope.part(name, "reads")}})
                    for name in names)
    given = {name: value for name, value in run.inputs.items() if run.sources.get(name) != "config"}
    if run.stage is None:
        return _command(run.workflow, None, given | {"skip": ",".join(run.skip)})
    # Место принимает только свои входы и данные, а запуск хранит и входы workflow, которые заменили его флаги.
    inputs, reads = scope.part(run.stage, "inputs"), scope.part(run.stage, "reads")
    return _command(run.workflow, run.stage, {name: value for name, value in given.items() if name in inputs and name not in reads} |
                    {name: data.get(name) for name in reads if name in run.flagged or name in written})


# Место, которое остановила ошибка, своих данных не записало, а повтор узнает по ним сделанное.
def _written(live: Live) -> dict[str, Any]:
    """Returns the data the present place could already write."""
    visit, found = live.run.visit, {}
    if visit is None:
        return {}
    for name, value in live.scope.part(visit.place, "writes").items():
        with suppress(ExpressionError):
            found[name] = live.scope.render(value, live.scope.inside(visit))
    return {name: value for name, value in found.items() if value is not None}


def _ahead(scope: Scope, place: str) -> Iterator[str]:
    """Returns the places a run has to go through from a place to its end."""
    for way in scope.places[scope.ids.index(place):]:
        name = way.item["id"]
        off = name in scope.run.skip or scope.change(name).get("enabled") is False
        if not off and scope.holds(way.item.get("if"), scope.outside()):
            yield name
        if "end" in way.next:
            return


def _command(workflow: str, stage: str | None, flags: Mapping[str, Any]) -> str:
    words = [word for name, value in flags.items() if value not in (None, "")
             for word in (f"--{name}", value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))]
    return shlex.join(["ah", "workflow", "run", workflow, *(["--stage", stage] if stage else []), *words])
