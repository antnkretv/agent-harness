"""Which run a call goes on with."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from core.lib.refusal import INVALID, Refusal
from core.registry.declarations import Owner

from ..journal.log import STARTED, WITH_BRANCH, Reader, Record, records_in, unfinished
from ..messages import msg
from .state import Run


def runs(group: Reader) -> list[Run]:
    """Returns the unfinished runs in the order of their start."""
    return [Run(name, records_in(group, name)) for name in unfinished(group)]


# Последнюю ветку запуска говорит его последнее событие: здесь - только запуски, которые на ней были.
def started(group: Reader, workflow: Owner, branch: str | None) -> list[str]:
    """Returns the runs of a workflow in the order of their start, with a branch the ones that were on it."""
    labels = {"type": [STARTED], "workflow": [workflow.id]}
    found = [Record(*body).event["run"] for body in group.records(labels=labels)]
    if not branch:
        return found
    here = {Record(*body).event["run"] for body in group.records(labels={"type": WITH_BRANCH, "branch": [branch]})}
    return [run for run in found if run in here]


# data - что дали данные запуска одного места: у него задачу мог назвать не вход. Одни умолчания задачу не называют.
def key_of(workflow: Owner, inputs: Mapping[str, Any], sources: Mapping[str, str], data: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the inputs that name the task of a new run."""
    found = _of_task(workflow, _with_data(workflow, inputs, data))
    return found if any(sources.get(name) != "config" or inputs.get(name) in (None, "") for name in found) else {}


# Не назван ни один вход с task - задачу называет текст, вход данных с kind: task.
def task_of(workflow: Owner, values: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the inputs that name the task."""
    if named := _of_task(workflow, values):
        return named
    texts = [spec["input"] for spec in workflow.data.get("data", {}).values() if spec.get("kind") == "task" and "input" in spec]
    return {name: values[name] for name in texts if values.get(name) not in (None, "")}


# given - workflow, по которому запуск идет, и только то, что назвал вызов, под маской. hide ставит ее на прежние значения: секретом
# значение могли назвать уже после начала запуска. None - нужен новый запуск.
def to_continue(found: Sequence[Run], workflow: Owner, stage: str | None, given: Callable[[Run], tuple[Owner, Mapping[str, Any]]],
                branch: str, hide: Callable[[Any], Any]) -> Run | None:
    """Returns the unfinished run of the task a call names, or the one of the branch."""
    def fits(run: Run) -> bool:
        owner, values = given(run)
        task = task_of(owner, values)
        return of_task(run, owner, task, hide) if task else run.branch == branch

    same = [run for run in found if run.workflow == workflow.id and run.stage == stage and fits(run)]
    if len(same) > 1:
        raise Refusal(INVALID, msg("runs_task", _listed(same, lambda run: workflow)))
    return same[0] if same else None


def of_task(run: Run, workflow: Owner, task: Mapping[str, Any], hide: Callable[[Any], Any]) -> bool:
    """Tells whether the values that name a task are the ones of a run."""
    known = hide(_known(run, workflow))
    return all(known.get(name) == value for name, value in task.items())


# id называет и законченный запуск: об этом говорит отказ.
def by_id(found: Sequence[Run], name: str | None, branch: str, workflow: Callable[[Run], Owner | None]) -> Run:
    """Returns the unfinished run a command inside a run is for."""
    if name is not None:
        run = next((run for run in found if run.id == name), None)
        if run is None:
            raise Refusal(INVALID, msg("run_unknown", name))
        return run
    here = [run for run in found if run.branch == branch]
    if not here:
        raise Refusal(INVALID, msg("run_none", branch or "HEAD"))
    if len(here) > 1:
        raise Refusal(INVALID, msg("runs_several", _listed(here, workflow)))
    return here[0]


def _of_task(workflow: Owner, known: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the inputs with task: true that have a value."""
    return {name: known[name] for name, spec in workflow.data.get("inputs", {}).items()
            if isinstance(spec, dict) and spec.get("task") and known.get(name) not in (None, "")}


def _with_data(workflow: Owner, inputs: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    """Returns inputs with the ones only the data give."""
    return {**inputs, **{spec["input"]: data[name] for name, spec in workflow.data.get("data", {}).items()
                         if inputs.get(spec.get("input", ""), 0) in (None, "") and data.get(name) is not None}}


def _listed(found: Sequence[Run], workflow: Callable[[Run], Owner | None]) -> str:
    """Names runs with their tasks and branches."""
    lines = []
    for run in found:
        owner = workflow(run)
        task = " ".join(f"--{name} {value}" for name, value in (task_of(owner, _known(run, owner)) if owner else {}).items())
        lines.append(" ".join(filter(None, (run.id, run.workflow, task, f"({run.branch or 'HEAD'})"))))
    return ", ".join(lines)


# Запуску одного места задачу мог дать не вход, а данные прошлого запуска.
def _known(run: Run, workflow: Owner) -> dict[str, Any]:
    """Returns the inputs of a run with the ones only its data give."""
    return _with_data(workflow, run.inputs, run.data if run.stage is not None else {})
