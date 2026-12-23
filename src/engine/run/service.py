"""Runs as commands and code of modules lead them."""

import copy
import os
import platform
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, NamedTuple

from core.config import current, machine
from core.config.effective import Config
from core.lib.refusal import INVALID, NOT_CLEAN, Refusal
from core.registry.declarations import Owner

from ..api.types import CommandSource, InputsSource, RunState
from ..definition import data
from ..definition.inputs import input_values, short_type, typed
from ..definition.places import section, stages, workflow_named
from ..definition.snapshot import files
from ..journal.log import Draft, Journal, Record, new_id, of_project, records_in
from ..messages import msg
from . import select
from .accept import headless
from .ahead import check_steps
from .copy import branch_of, enter
from .launch import check, check_code, check_release
from .live import Live, Warn, contents, opened
from .lock import forget, held
from .returns import Change, restarted
from .state import Run
from .steps import Result
from .walk import Headless, go, position, refuse_lost, settle, skip_place

By = Literal["run", "next", "report", "resume"]


class Call(NamedTuple):
    """Call that starts a run or goes on with one."""

    flags: Mapping[str, object]
    sources: Mapping[str, InputsSource]    # и для stage со skip
    source: str = "local"
    attended: bool = True
    agent: str | None = None
    stage: str | None = None
    skip: Sequence[str] | None = None      # None - вызов skip не назвал


class Service:
    """Runs of the project of the current directory."""

    def __init__(self, config: Config, warn: Warn) -> None:
        check_release()
        self.config = config
        self.journal = of_project(config, warn)
        self._warn = warn

    # Поиск и начало идут одной группой записи: два процесса не начнут два запуска одной задачи.
    def begin(self, name: str, call: Call) -> tuple[str, bool]:
        """Returns the run of the task a call names and whether the call has started it."""
        workflow = workflow_named(self.config.owners, name)
        branch = branch_of(self.config.project.workdir)
        declared = workflow.data.get("inputs", {})
        given = typed({key: short_type(spec) for key, spec in declared.items()}, call.flags)
        # Проверки идут до группы записи, а отказ нужен, только если продолжать нечего.
        ready: dict[str, Any] | Refusal
        try:
            ready = self._started(workflow, call, branch)
        except Refusal as error:
            ready = error
        with self.journal.writing() as group:
            found = select.runs(group)
            runs = [run for run, _ in found]
            run = select.to_continue(runs, workflow, call.stage, given, branch)
            if run:
                return run.id, False
            if isinstance(ready, Refusal):
                raise ready
            launch, id_, texts = ready, new_id(), ready["texts"]
            started = {**launch["data"], "snapshot": {path: self.journal.kept(group, id_, text) for path, text in texts.items()}}
            if launch["files"]:
                started["files"] = {name: self.journal.kept(group, id_, text) for name, text in launch["files"].items()}
            common = {"run": id_, "source": call.source, "workflow": name, "branch": branch, "agent": call.agent,
                      "issue": str(started["inputs"].get("issue") or "")}
            self.journal.append(group, common, [Draft("engine/run.started", started, marks={
                "attended": call.attended, "agent": call.agent})])
        taken = next((run for run in runs if run.branch == branch and run.moved), None)
        if taken and branch:
            self._warn(msg("branch_taken", branch, taken.id))
        return id_, True

    def lead(self, run: str, act: Callable[[Live], object], *, move: bool = True, wait: float | None = None) -> Live:
        """Does something with a run and goes on with it while it may."""
        result: Result | None = None
        limit = self.config.values.at(("engine", "limits", "lockWait")) if wait is None else wait
        while True:
            with held(self.config.project, run, limit):
                live = self._open(run, move)
                if result is not None:
                    settle(live, result)
                else:
                    if move:
                        refuse_lost(live)
                    act(live)
                try:
                    if move:
                        go(live)
                except Headless:
                    pass
                else:
                    if live.run.ended:
                        forget(self.config.project, run)
                    return live
            # Отчет сдает CLI агента, поэтому блокировку на это время держать нельзя.
            result = headless(live)

    def find(self, name: str | None) -> str:
        """Returns the run a command inside a run is for."""
        with self.journal.reading() as group:
            runs = [run for run, _ in select.runs(group)] if group else []
            finished = bool(name and group and group.records(name)) and name not in [run.id for run in runs]
        if finished:
            raise Refusal(INVALID, msg("run_ended", name))
        return select.by_id(runs, name, branch_of(self.config.project.workdir), self._workflow).id

    def of_attempt(self, attempt: str) -> str:
        """Returns the run of a task of an agent."""
        with self.journal.reading() as group:
            for body in group.records(labels={"type": ["engine/agent.task.assigned"]}) if group else []:
                event = Record(*body).event
                if event["data"]["attempt"] == attempt:
                    return event["run"]
        raise Refusal(INVALID, msg("attempt_unknown", attempt))

    def _open(self, run: str, move: bool) -> Live:
        """Opens a run by its events in the working copy of its branch."""
        with self.journal.reading() as group:
            records = records_in(group, run) if group else []
        if not records:
            raise Refusal(INVALID, msg("run_unknown", run))
        config = self.config
        if move:
            state = Run(run)
            state.apply(records)
            if state.ended:
                raise Refusal(NOT_CLEAN, msg("run_ended", run))
            told = enter(config.project, state.branch)
            if told:
                self._warn(told)
            config = current.valid()
        live = opened(config, Journal(self.journal.directory, config.secret_values(), self._warn), records, self._warn)
        if live.run.ended:
            raise Refusal(NOT_CLEAN, msg("run_ended", run))
        return live

    def _workflow(self, run: Run) -> Owner | None:
        return self.config.owners.get(run.workflow)

    def _started(self, workflow: Owner, call: Call, branch: str) -> dict[str, Any]:
        """Checks a new run and returns the data of its first event with its texts."""
        config = self.config
        last = self._last(workflow, branch) if call.stage else {}
        launch = check(config, workflow, call.flags, stage=call.stage, skip=call.skip or (), last=last)
        check_code(config, workflow, launch.skip, call.stage)
        check_steps(config, workflow, launch, stage=call.stage, attended=call.attended, source=call.source,
                    agent=call.agent)
        changes = section(config.values.tree, workflow.id).get("stages", {})
        off = {place["id"] for place, _ in stages(config, workflow) if changes.get(place["id"], {}).get("enabled") is False}
        skip = [place["id"] for place, _ in stages(config, workflow) if place["id"] in {*launch.skip, *off}] if not call.stage else []
        sources: dict[str, InputsSource] = {name: call.sources.get(name, "caller") if name in launch.given else "config"
                                            for name in launch.inputs}
        sources |= {name: call.sources.get(name, "caller") for name, value in (("stage", call.stage), ("skip", call.skip)) if value}
        started = {
            "kit": machine.kit()["version"],
            "system": {"os": " ".join((platform.system(), platform.release(), platform.machine())), "python": platform.python_version()},
            "workflow": workflow.id, "version": workflow.data["version"], "inputs": launch.inputs, "sources": sources,
            "config": {path: {"value": found["value"], "source": found["source"]} for path, found in config.effective().items()}, **({"stage": call.stage} if call.stage else {}), **({"skip": skip} if skip else {}),
            **({"data": launch.data} if launch.data else {})}
        owners = (owner for place, owner in stages(config, workflow) if call.stage in (None, place["id"]))
        return {"data": started, "texts": {path: file.read_text(encoding="utf-8") for path, file in files(workflow, owners).items()},
                "files": contents(data.declared(config, workflow), launch.data, config.project.workdir)}

    # Запуск этой ветки ближе: у другой ветки другая задача.
    def _last(self, workflow: Owner, branch: str) -> Mapping[str, Any]:
        """Returns the data of the last run of a workflow."""
        started = [event for event in self.journal.started() if event.get("workflow") == workflow.id]
        found: list[Run] = []
        for event in started:
            run = Run(event["run"])
            run.apply(self.journal.whole(self.journal.records(event["run"])))
            if run.data:
                found.append(run)
        near = [run for run in found if run.branch == branch] or found
        return near[-1].data if near else {}


# Шаг называют вместе с местом: одно имя бывает у шагов разных мест.
def skip(live: Live, target: str, reason: str, source: CommandSource) -> None:
    """Leaves out the place or the step a blocked run stands on."""
    run = live.run
    place, _, step = target.partition(".")
    here, at = position(live)
    known = [way.item["id"] for way in live.scope.places]
    if place not in known or (step and step not in live.scope.order(place)):
        raise Refusal(INVALID, msg("place_unknown", target))
    if not run.blocked:
        raise Refusal(NOT_CLEAN, msg("run_not_blocked", run.id))
    if place != here or (step and step != at):
        raise Refusal(INVALID, msg("skip_elsewhere", target, ".".join(filter(None, (here, at)))))
    live.emit(Draft("engine/run.unblocked", {"command": "skip", "source": source}))
    if step:
        live.emit(Draft("engine/step.skipped", {"reason": reason}, place, step))
    else:
        skip_place(live, place, "command", reason)


# Рабочую копию меняет сам запуск, вызвавшему коду она возвращается. Пустой skip - вызов его не назвал.
def from_code(workflow: str, inputs: Mapping[str, object], *, inputs_source: InputsSource, source: str, attended: bool,
              agent: str | None, stage: str | None, skip: Sequence[str]) -> RunState:
    """Starts a run or goes on with the unfinished one of the task for the code of a module."""
    here = Path.cwd()
    call = Call(inputs, dict.fromkeys((*inputs, "stage", "skip"), inputs_source), source, attended, agent, stage, skip or None)
    try:
        service = Service(current.valid(), lambda text: print(f"ah: {text}", file=sys.stderr))
        name, started = service.begin(workflow, call)

        def act(live: Live) -> None:
            if not started:
                renew(live, "run", call)

        return service.lead(name, act).run.status
    finally:
        os.chdir(here)


# Новое значение не меняет запуск, пока его не приняли все проверки.
def renew(live: Live, by: By, call: Call | None = None) -> None:
    """Takes new values of a run and returns it to the step they change."""
    run, config, workflow = live.run, live.config, live.workflow
    if run.stage is None:
        changes, sources, skip = _changed(live, call or Call({}, {}))
    else:
        changes, sources, skip = _changed_place(live, call or Call({}, {}))
    if not changes and skip is None and by in ("next", "report") and run.status != "running":
        return
    inputs: dict[str, Any] = {name: {"value": value, "was": run.inputs.get(name), "source": sources[name]}
                              for name, value in changes.items()}
    if skip is not None:
        inputs["skip"] = {"value": skip, "was": run.skip, "source": sources["skip"]}
    given = {name: changes[spec["input"]] if changes[spec["input"]] != "" else None for name, spec in live.scope.data.items()
             if spec.get("input") in changes and (name in run.given or name not in run.versions)}
    written = {"data": given, "versions": {name: run.versions.get(name, 0) + 1 for name in given}} if given else {}
    kept = live.files(given) if given else {}
    before = copy.deepcopy(run)
    live.emit(Draft("engine/run.resumed", {
        "by": by, "kit": machine.kit()["version"], **({"inputs": inputs} if inputs else {}), **written,
        **({"files": kept} if kept else {})}))

    def change(name: str) -> Change:
        def put(state: Run) -> None:
            state.inputs[name] = changes[name]
            state.data.update({key: value for key, value in given.items() if live.scope.data[key]["input"] == name})
        return put

    _return(live, before, {f"inputs.{name}": change(name) for name in changes})
    _tell_late(live, list(changes))


def decide(live: Live, number: int, decision: Literal["deferred", "dropped"], reason: str) -> None:
    """Takes the decision of a human about a requirement."""
    found = next((item for item in live.run.requirements if item["id"] == number), None)
    if found is None:
        raise Refusal(NOT_CLEAN, msg("requirement_none", number))
    before = copy.deepcopy(live.run)
    place, step = live.run.visit.place if live.run.visit else None, live.run.step.step if live.run.step else None
    live.emit(Draft(f"engine/requirement.{decision}", {"number": number, "reason": reason}, place, step))
    after = live.run.requirements

    def put(state: Run) -> None:
        state.requirements = after

    changed = "run.deferred" if before.deferred != live.run.deferred else "run.requirements"
    _return(live, before, {changed: put})


def resume(live: Live, source: CommandSource) -> None:
    """Lets a blocked run go on."""
    if not live.run.blocked:
        raise Refusal(NOT_CLEAN, msg("run_not_blocked", live.run.id))
    live.emit(Draft("engine/run.unblocked", {"command": "resume", "source": source}))
    renew(live, "resume")


def cancel(live: Live, reason: str | None, source: CommandSource) -> None:
    """Ends a run without a result."""
    live.emit(Draft("engine/run.cancelled", {**({"reason": reason} if reason else {}), "source": source}))


def reply(live: Live, changes: str | None, source: CommandSource) -> None:
    """Answers a step that waits for a human."""
    step, visit = live.run.step, live.run.visit
    if step is None or visit is None or live.run.blocked or not waits_for_human(live.run):
        raise Refusal(NOT_CLEAN, msg("nobody_waits", live.run.id))
    answer = {"accepted": True} if changes is None else {"accepted": False, "text": changes}
    live.emit(Draft("engine/human.reply", {**answer, "source": source}, visit.place, step.step))


def waits_for_human(run: Run) -> bool:
    """Tells whether a run waits for the answer of a human."""
    return bool(run.step and run.step.uses == "wait" and run.step.input.get("event") == "engine/human.reply")


# Умолчание конфига действует сразу, но задачу запуска не меняет.
def _changed(live: Live, call: Call) -> tuple[dict[str, Any], dict[str, InputsSource], list[str] | None]:
    """Returns the inputs whose values are new, their sources and the new places to skip."""
    run, config, workflow = live.run, live.config, live.workflow
    declared = workflow.data.get("inputs", {})
    given = typed({name: short_type(spec) for name, spec in declared.items()}, call.flags)
    task = set(select.task_of(workflow, run.inputs))
    present = {name: value for name, value in input_values(config, workflow, {}).items()
               if run.sources.get(name) == "config" and name not in task}
    kept = {name: value for name, value in run.inputs.items() if name not in present}
    done = [name for name, outcome in run.outcomes.items() if outcome == "success"]
    launch = check(config, workflow, {**kept, **given}, skip=run.skip if call.skip is None else call.skip, done=done)
    changes = {name: value for name, value in launch.inputs.items() if value != run.inputs.get(name)}
    sources: dict[str, InputsSource] = {name: call.sources.get(name, "caller") if name in given else "config" for name in changes}
    skip = launch.skip if call.skip is not None and launch.skip != run.skip else None
    return changes, sources | {"skip": call.sources.get("skip", "caller")}, skip


def _changed_place(live: Live, call: Call) -> tuple[dict[str, Any], dict[str, InputsSource], None]:
    """Returns the new values of a run of one place."""
    if not call.flags:
        return {}, {}, None
    launch = check(live.config, live.workflow, call.flags, stage=live.run.stage, last=live.run.data)
    changes = {name: launch.inputs[name] for name in launch.given if launch.inputs[name] != live.run.inputs.get(name)}
    return changes, {name: call.sources.get(name, "caller") for name in changes}, None


# Условие места стало ложным или его назвал --skip - место пропускается целиком.
def _return(live: Live, before: Run, changes: Mapping[str, Change]) -> None:
    """Returns a run to the step whose result has changed."""
    run, scope = live.run, live.scope
    if run.visit is None or run.stage is not None:
        return
    place = run.visit.place
    if place in run.skip:
        skip_place(live, place, "flag", place)
        return
    condition = next(way.item for way in scope.places if way.item["id"] == place).get("if")
    if changes and not scope.holds(condition, scope.outside()):
        skip_place(live, place, "condition", str(condition))
        return
    found = restarted(live, before, changes)
    if found:
        live.emit(found)


def _tell_late(live: Live, names: Sequence[str]) -> None:
    """Names new values that only the places behind would take."""
    ids = [way.item["id"] for way in live.scope.places]
    here = position(live)[0]
    ahead = ids[ids.index(here):] if here in ids else []
    for name in names:
        users = [place for place in ids if live.scope.uses_input(place, name)]
        if users and not set(users) & set(ahead):
            live.warn(msg("value_late", name, ", ".join(users)))
