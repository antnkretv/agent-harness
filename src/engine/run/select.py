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


# Не назван ни один вход с task - задачу называет текст, вход данных с kind: task.
def task_of(workflow: Owner, values: Mapping[str, Any]) -> dict[str, Any]:
    """Returns the inputs that name the task."""
    declared = workflow.data.get("inputs", {})
    named = {name: values[name] for name, spec in declared.items()
             if isinstance(spec, dict) and spec.get("task") and values.get(name) not in (None, "")}
    if named:
        return named
    texts = [spec["input"] for spec in workflow.data.get("data", {}).values() if spec.get("kind") == "task" and "input" in spec]
    return {name: values[name] for name in texts if values.get(name) not in (None, "")}


# given - только то, что назвал вызов. None - нужен новый запуск.
def to_continue(found: Sequence[Run], workflow: Owner, stage: str | None, given: Mapping[str, Any], branch: str) -> Run | None:
    """Returns the unfinished run of the task a call names, or the one of the branch."""
    same = [run for run in found if run.workflow == workflow.id and run.stage == stage]
    task = task_of(workflow, given)
    if task:
        return _single([run for run in same if of_task(run, workflow, task)], workflow)
    return _single([run for run in same if run.branch == branch], workflow)


# Запуску одного места задачу мог дать не вход, а данные прошлого запуска.
def of_task(run: Run, workflow: Owner, task: Mapping[str, Any]) -> bool:
    """Tells whether the values that name a task are the ones of a run."""
    known = dict(run.inputs)
    if run.stage is not None:
        known |= {spec["input"]: run.data[name] for name, spec in workflow.data.get("data", {}).items()
                  if known.get(spec.get("input", ""), 0) in (None, "") and run.data.get(name) is not None}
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


def _single(found: Sequence[Run], workflow: Owner) -> Run | None:
    if len(found) > 1:
        raise Refusal(INVALID, msg("runs_several", _listed(found, lambda run: workflow)))
    return found[0] if found else None


def _listed(found: Sequence[Run], workflow: Callable[[Run], Owner | None]) -> str:
    """Names runs with their tasks and branches."""
    lines = []
    for run in found:
        owner = workflow(run)
        task = " ".join(f"--{name} {value}" for name, value in (task_of(owner, run.inputs) if owner else {}).items())
        lines.append(" ".join(filter(None, (run.id, run.workflow, task, f"({run.branch or 'HEAD'})"))))
    return ", ".join(lines)
