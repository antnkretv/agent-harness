"""Runs as commands and code of modules lead them."""

import copy
import os
import platform
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, suppress
from pathlib import Path
from typing import Any, Literal, NamedTuple

from core.config import current, machine
from core.config.effective import Config
from core.lib.mask import mask, mask_json
from core.lib.refusal import INVALID, NOT_CLEAN, Refusal
from core.registry.declarations import Owner

from ..api.types import CommandSource, InputsSource, RunState
from ..definition import data
from ..definition.inputs import apart, input_values, short_type, typed
from ..definition.places import section, stages, workflow_named
from ..definition.snapshot import files
from ..definition.values import ExpressionError
from ..journal.log import Draft, Journal, Record, Warn, new_id, of_project, records_in
from ..messages import msg
from . import select
from .accept import blocked, headless
from .ahead import check_steps
from .answer import of, warn
from .copy import branch_of, enter
from .launch import check, check_base, check_code, check_release, place_flags
from .live import Live, contents, delivered, note, restored
from .lock import forget, held
from .returns import Change, restarted
from .scope import Scope
from .state import Run
from .steps import Result
from .walk import Headless, go, leading, position, refuse_lost, settle, skip_place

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


_BY_CALL = ("engine/run.resumed", "engine/requirement.deferred", "engine/requirement.dropped")
_SAME = Call({}, {})   # вызов новых значений не назвал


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
        secrets = self.config.secret_values()
        given = mask_json(typed({key: short_type(spec) for key, spec in declared.items()}, call.flags), secrets)

        # Журнал хранит входы под маской, поэтому и сравнивают их под ней. Флаги места значат то, что говорят файлы самого запуска: нынешние могли с тех пор измениться.
        def named(run: Run) -> tuple[Owner, Mapping[str, Any]]:
            if call.stage is None:
                return workflow, given
            config, owner = current.valid(), workflow
            with suppress(Refusal):   # снимок не восстановить: об этом скажет продолжение запуска
                owner = restored(config, self.journal, run)
            return owner, mask_json(place_flags(config, owner, call.stage, call.flags)[0], secrets)

        # Проверки идут до группы записи, а отказ нужен, только если продолжать нечего.
        ready: dict[str, Any] | Refusal
        try:
            ready = self._started(workflow, call, branch)
        except Refusal as error:
            ready = error
        with self.journal.together(), self.journal.writing() as group:
            runs = select.runs(group)
            run = select.to_continue(runs, workflow, call.stage, named, branch, lambda value: mask_json(value, secrets))
            if run:
                return run.id, False
            if isinstance(ready, Refusal):
                raise ready
            launch, id_, texts = ready, new_id(), ready["texts"]
            started = {**launch["data"], "snapshot": {path: self.journal.kept(group, id_, text) for path, text in texts.items()}}
            if launch["files"]:
                started["files"] = {name: self.journal.kept(group, id_, text) for name, text in launch["files"].items()}
            shared = {"run": id_, "source": call.source, "workflow": name, "branch": branch, "agent": call.agent,
                      "task": mask_json(select.key_of(workflow, started["inputs"], started["sources"], started.get("data", {}) if call.stage else {}), secrets)}
            written = self.journal.append(group, shared, [Draft("engine/run.started", started, marks={
                "attended": call.attended, "agent": call.agent, "flagged": launch["flagged"], "past": launch["past"],
                "requirements": mask_json(launch["requirements"], secrets), "hidden": [path for path, text in texts.items() if mask(text, secrets) != text]})])
        delivered(self.config, self.journal, written, lambda group: shared, self._warn)
        taken = next((run for run in runs if run.branch == branch and run.moved), None)
        own = apart(declared)
        if taken and branch and not (own and started["inputs"].get(own)):
            self._warn(msg("branch_taken_apart", branch, taken.id, own) if own else msg("branch_taken", branch, taken.id))
        return id_, True

    # brief - вызвавший ждать шагов не может: запуск встает перед первым из них.
    def lead(self, run: str, act: Callable[[Live], object], *, wait: float | None = None, brief: bool = False) -> Live:
        """Does something with a run and goes on with it while it may."""
        result: Result | None = None
        while True:
            with self._held(run, wait), leading(live := self._open(run)):
                live.brief = brief
                if result is not None:
                    settle(live, result)
                else:
                    refuse_lost(live)
                    act(live)
                try:
                    go(live)
                except Headless:
                    pass
                else:
                    if live.run.ended:
                        forget(self.config.project, run)
                    return live
            # Отчет сдает CLI агента, поэтому блокировку на это время держать нельзя.
            with leading(live):
                result = headless(live)

    # Файлы workflow для отмены не нужны: их могло уже не быть ни в проекте, ни в этой рабочей копии.
    def cancel(self, name: str, reason: str | None, source: CommandSource, wait: float | None) -> None:
        """Ends a run without a result."""
        with self._held(name, wait):
            note(self.config, self.journal, self._unfinished(name), self._warn,
                 Draft("engine/run.cancelled", {**({"reason": reason} if reason else {}), "source": source}))
            forget(self.config.project, name)

    def find(self, name: str | None) -> str:
        """Returns the run a command inside a run is for."""
        with self.journal.reading() as group:
            runs = select.runs(group) if group else []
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

    def _held(self, run: str, wait: float | None) -> AbstractContextManager[None]:
        """Holds the lock of a run, by default as long as the config lets wait for it."""
        return held(self.config.project, run, self.config.values.at(("engine", "limits", "lockWait")) if wait is None else wait)

    def _unfinished(self, run: str) -> Run:
        """Returns a run by its events unless it has ended."""
        records = self.journal.whole(run)
        if not records:
            raise Refusal(INVALID, msg("run_unknown", run))
        state = Run(run, records)
        if state.ended:
            raise Refusal(INVALID, msg("run_ended", run))
        return state

    def _open(self, run: str) -> Live:
        """Opens a run in the working copy of its branch."""
        state = self._unfinished(run)
        settled = self._settled(state)
        told = enter(self.config.project, state.branch if settled else state.standing or state.branch, state.id,
                     stays=not settled and self._cut(state), own=self._workflow(state) is None or self._branch_data(state) is not None)
        if told:
            self._warn(told)
        config = current.valid()
        return Live(config, Journal(self.journal.directory, config.secret_values(), self._warn), state, self._warn)

    def _workflow(self, run: Run) -> Owner | None:
        return self.config.owners.get(run.workflow)

    def _branch_data(self, run: Run) -> str | None:
        """Returns the name of the data that hold the branch a run makes for itself."""
        workflow = self._workflow(run)
        return data.of_kind(data.declared(self.config, workflow), "branch") if workflow else None

    # Workflow или место без своей ветки весь запуск идут на той, с которой он начат.
    def _settled(self, run: Run) -> bool:
        """Tells whether the branch of a run is the one it stays on."""
        workflow, name = self._workflow(run), self._branch_data(run)
        if workflow is None or name is None or run.data.get(name):
            return True
        stage = next((stage for place, stage in stages(self.config, workflow) if place["id"] == run.stage), None)
        return run.stage is not None and (stage is None or name not in stage.data.get("writes", {}))

    # Процесс умер посреди шага, и на какой ветке он оставил клон, журнал не знает. Ветка другого запуска - точно не его.
    def _cut(self, run: Run) -> bool:
        """Tells whether the branch of the working copy may be the work of an interrupted step."""
        step, here = run.step, branch_of(self.config.project.workdir)
        if step is None or step.status is not None or step.attempt or step.waiting is not None:
            return False
        with self.journal.reading() as group:
            return not any(here in (other.branch, other.standing) for other in (select.runs(group) if group else []) if other.id != run.id)

    def _started(self, workflow: Owner, call: Call, branch: str) -> dict[str, Any]:
        """Checks a new run and returns the data of its first event with its texts."""
        config, places = self.config, list(stages(self.config, workflow))
        last = self._last(workflow, call.stage, call.flags, branch) if call.stage else None
        launch = check(config, workflow, call.flags, stage=call.stage, skip=call.skip or (), last=last.data if last else {})
        check_code(config, workflow, launch.skip, call.stage)
        check_base(config, workflow, launch, call.stage)
        check_steps(config, workflow, launch, stage=call.stage, attended=call.attended, source=call.source,
                    agent=call.agent)
        changes = section(config.values.tree, workflow.id).get("stages", {})
        skip = [] if call.stage else [name for name in (place["id"] for place, _ in places)
                                      if name in launch.skip or changes.get(name, {}).get("enabled") is False]
        sources: dict[str, InputsSource] = {name: call.sources.get(name, "caller") if name in launch.given else "config"
                                            for name in launch.inputs}
        sources |= {name: call.sources.get(name, "caller") for name, value in (("stage", call.stage), ("skip", call.skip)) if value}
        started = {
            "kit": machine.kit()["version"],
            "system": {"os": " ".join((platform.system(), platform.release(), platform.machine())), "python": platform.python_version()},
            "workflow": workflow.id, "version": workflow.data["version"], "inputs": launch.inputs, "sources": sources,
            "config": {path: {"value": found["value"], "source": found["source"]} for path, found in config.effective().items()},
            **({"stage": call.stage} if call.stage else {}), **({"skip": skip} if skip else {}),
            **({"data": launch.data} if launch.data else {})}
        owners = (owner for place, owner in places if call.stage in (None, place["id"]))
        return {"data": started, "flagged": launch.flagged, "past": launch.past, "requirements": last.requirements if last else [],
                "texts": {path: file.read_text(encoding="utf-8") for path, file in files(workflow, owners).items()},
                "files": contents(data.declared(config, workflow), launch.data, config.project.workdir)}

    # Не назвали задачу - ее говорит ветка. Вызов назвал хоть одни данные - прошлые не нужны.
    def _last(self, workflow: Owner, place: str, flags: Mapping[str, object], branch: str) -> Run | None:
        """Returns the last run of the task a call names, or of the branch, that has data."""
        inputs, flagged = place_flags(self.config, workflow, place, flags)
        secrets = self.config.secret_values()
        task = mask_json(select.task_of(workflow, inputs), secrets)
        if flagged:
            return None
        with self.journal.reading() as group:
            if group is None:
                return None
            for name in reversed(select.started(group, workflow, None if task else branch)):
                run = Run(name, records_in(group, name))
                same = select.of_task(run, workflow, task, lambda value: mask_json(value, secrets)) if task else run.branch == branch
                if run.data and same:
                    return run
        return None


# Шаг называют вместе с местом: одно имя бывает у шагов разных мест.
def skip(live: Live, target: str, reason: str, source: CommandSource) -> None:
    """Leaves out the place or the step a blocked run stands on."""
    run = live.run
    place, _, step = target.partition(".")
    here, at = position(live)
    known = live.scope.ids
    if place not in known or (step and step not in live.scope.order(place)):
        raise Refusal(INVALID, msg("place_unknown", target))
    if not run.blocked:
        raise Refusal(NOT_CLEAN, msg("run_not_blocked", run.id))
    if place != here or (step and step != at):
        raise Refusal(INVALID, msg("skip_elsewhere", target, ".".join(filter(None, (here, at)))))
    with live.together():
        live.emit(Draft("engine/run.unblocked", {"command": "skip", "source": source}))
        if step:
            live.emit(Draft("engine/step.skipped", {"reason": reason}, place, step))
        else:
            skip_place(live, place, "command", reason)


class _New(NamedTuple):
    """Values a call or the config changes in a run."""

    inputs: dict[str, Any]
    sources: dict[str, InputsSource]
    skip: list[str] | None = None
    data: Mapping[str, Any] = {}
    flagged: Sequence[str] = ()
    past: Sequence[str] = ()


# Рабочую копию меняет сам запуск, вызвавшему коду она возвращается. Пустой skip - вызов его не назвал.
def from_code(workflow: str, inputs: Mapping[str, object], *, inputs_source: InputsSource, source: str, attended: bool,
              agent: str | None, stage: str | None, skip: Sequence[str]) -> RunState:
    """Starts a run or goes on with the unfinished one of the task for the code of a module."""
    here = Path.cwd()
    call = Call(inputs, dict.fromkeys((*inputs, "stage", "skip"), inputs_source), source, attended, agent, stage, skip or None)
    try:
        service = Service(current.valid(), warn)
        name, started = service.begin(workflow, call)

        def act(live: Live) -> None:
            if not started:
                renew(live, "run", call)

        live = service.lead(name, act)
        if not attended and (told := of(live).text):   # терминала нет, ответ читают в журнале задания
            warn(told)
        return live.run.status
    finally:
        os.chdir(here)


# Новое значение не меняет запуск, пока его не приняли все проверки: события first пишутся после них.
def renew(live: Live, by: By, call: Call = _SAME, first: Sequence[Draft] = ()) -> None:
    """Takes new values of a run and returns it to the step they change."""
    run = live.run
    new = (_changed if run.stage is None else _changed_place)(live, call)
    changes, sources, skip = new.inputs, new.sources, new.skip
    if not changes and not new.data and skip is None and by in ("next", "report") and run.status != "running":
        return
    inputs: dict[str, Any] = {name: {"value": value, "was": run.inputs.get(name), "source": sources[name]}
                              for name, value in changes.items()}
    if skip is not None:
        inputs["skip"] = {"value": skip, "was": run.skip, "source": sources["skip"]}
    given: dict[str, Any] = {name: changes[source] if changes[source] != "" else None
                             for name, source in data.from_inputs(live.scope.data, alone=run.stage is not None).items()
                             if source in changes and (name in run.given or name not in run.versions)
                             and name not in (*run.flagged, *run.past)}
    given |= new.data
    before = copy.deepcopy(run)

    def change(name: str) -> Change:
        def put(state: Run) -> None:
            state.inputs[name], state.sources[name] = changes[name], sources[name]
            state.data.update({key: value for key, value in given.items() if live.scope.data[key].get("input") == name})
        return put

    def change_data(name: str) -> Change:
        def put(state: Run) -> None:
            state.data[name] = given[name]
        return put

    alone = [name for name in new.data if live.scope.data[name].get("input") not in changes]
    puts = {f"inputs.{name}": change(name) for name in changes} | {f"data.{name}": change_data(name) for name in alone}
    with live.together():
        live.emit(*first, Draft("engine/run.resumed", {
            "by": by, "kit": machine.kit()["version"], **({"inputs": inputs} if inputs else {}), **live.versioned(given)},
            marks={"flagged": list(new.flagged), "past": list(new.past)}))
        _return(live, before, puts)
    _tell_late(live, before.visit.place if before.visit else position(live)[0], list(changes))


def decide(live: Live, number: int, decision: Literal["deferred", "dropped"], reason: str) -> None:
    """Takes the decision of a human about a requirement."""
    found = next((item for item in live.run.requirements if item["id"] == number), None)
    if found is None:
        raise Refusal(NOT_CLEAN, msg("requirement_none", number))
    before = copy.deepcopy(live.run)

    def put(state: Run) -> None:
        state.decide(number, decision)

    with live.together():
        live.emit(Draft(f"engine/requirement.{decision}", {"number": number, "reason": reason}, *live.run.at))
        _return(live, before, {"run.deferred" if before.deferred != live.run.deferred else "run.requirements": put})


def resume(live: Live, source: CommandSource) -> None:
    """Lets a blocked run go on."""
    if not live.run.blocked:
        raise Refusal(NOT_CLEAN, msg("run_not_blocked", live.run.id))
    renew(live, "resume", first=[Draft("engine/run.unblocked", {"command": "resume", "source": source})])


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
def _changed(live: Live, call: Call) -> _New:
    """Returns what is new for a run of a workflow."""
    run, config, workflow = live.run, live.config, live.workflow
    declared = workflow.data.get("inputs", {})
    given = typed({name: short_type(spec) for name, spec in declared.items()}, call.flags)
    task = set(select.task_of(workflow, run.inputs))
    present = {name: value for name, value in input_values(config, workflow, {}).items()
               if run.sources.get(name) == "config" and name not in task}
    kept = {name: value for name, value in run.inputs.items() if name not in present}
    done = [name for name, outcome in run.outcomes.items() if outcome == "success"]
    launch = check(config, workflow, {**kept, **given}, skip=run.skip if call.skip is None else call.skip, done=done)
    changes = {name: value for name, value in launch.inputs.items() if live.hidden(value) != live.hidden(run.inputs.get(name))}
    sources: dict[str, InputsSource] = {name: call.sources.get(name, "caller") if name in given else "config" for name in changes}
    if changes:
        check_steps(config, workflow, launch._replace(skip=[*launch.skip, *done]), stage=None, attended=run.attended,
                    source=run.source, agent=run.agent)
    skip = launch.skip if call.skip is not None and launch.skip != run.skip else None
    return _New(changes, sources | {"skip": call.sources.get("skip", "caller")}, skip)


# Прежние флаги остаются, пустые тоже: проверки до первого шага смотрят на все значения сразу. Вызов назвал данные - данные прошлого
# запуска уходят, как и у нового: иначе новая версия смешалась бы со старым коммитом.
def _changed_place(live: Live, call: Call) -> _New:
    """Returns what is new for a run of one place."""
    run, place = live.run, live.run.stage
    assert place
    reads = [name for name in live.scope.part(place, "reads") if name in live.scope.data]
    flags: dict[str, object] = {name: run.inputs[name] for name in live.scope.part(place, "inputs")
                                if name in run.inputs and run.sources.get(name, "config") != "config"}
    flags |= {name: "" if run.data.get(name) is None else run.data[name] for name in run.flagged}
    past = [] if any(name in call.flags for name in reads) else run.past
    launch = check(live.config, live.workflow, {**flags, **call.flags}, stage=place, last={name: run.data.get(name) for name in past})
    task = set(select.task_of(live.workflow, run.inputs))
    changes = {name: value for name, value in launch.inputs.items()
               if live.hidden(value) != live.hidden(run.inputs.get(name)) and (name in launch.given or name not in task)}
    values = {name: launch.data.get(name) for name in reads
              if (name in call.flags or name in set(run.past) - set(past)) and live.hidden(launch.data.get(name)) != live.hidden(run.data.get(name))}
    if changes or values:
        check_steps(live.config, live.workflow, launch, stage=place, attended=run.attended, source=run.source, agent=run.agent)
    return _New(changes, {name: call.sources.get(name, "caller") if name in launch.given else "config" for name in changes},
                data=values, flagged=launch.flagged, past=launch.past)


# Условие места стало ложным или его назвал --skip - место пропускается целиком.
def _return(live: Live, before: Run, changes: Mapping[str, Change]) -> None:
    """Returns a run to the step whose result has changed."""
    run, scope = live.run, live.scope
    if run.visit is None:
        return
    place = run.visit.place
    if run.stage is None:   # запуск одного места условие места не спрашивает
        if place in run.skip:
            skip_place(live, place, "flag", place)
            return
        condition = scope.place(place).get("if")
        try:
            goes = not changes or condition is None or scope.holds(condition, _entered(live).outside())
        except ExpressionError as error:
            live.emit(blocked(live, "error", f"{place}: {error}", place))
            return
        if not goes:
            skip_place(live, place, "condition", str(condition))
            return
    found = restarted(live, before, changes)
    if found:
        live.emit(found)


def _tell_late(live: Live, here: str | None, names: Sequence[str]) -> None:
    """Names new values that only the places behind would take."""
    ids = live.scope.ids
    ahead = ids[ids.index(here):] if here in ids else []
    for name in names:
        users = [place for place in ids if live.scope.uses_input(place, name)]
        if users and not set(users) & set(ahead):
            live.warn(msg("value_late", name, ", ".join(users)))


# Требования и данные, которые с тех пор изменило само место, его условию не указ, а новые значения и решения человека - да.
def _entered(live: Live) -> Scope:
    """Returns the values the condition of the present place goes by."""
    records = live.journal.whole(live.run.id)
    start = max(number for number, record in enumerate(records) if record.event["type"] == "engine/stage.started")
    state = Run(live.run.id, [*records[:start], *(record for record in records[start:] if record.event["type"] in _BY_CALL)])
    return Scope(live.config, live.workflow, state)
