"""cicd.ci: a run of a triggers row by the event of the CI job."""

from typing import Any

from core.api import ActionResult, config
from core.api.types import ApiError
from engine.api import workflows

from ..jobs import apps, rows
from ..jobs.calls import ask
from ..jobs.label import labelled
from ..messages import msg
from ..types import CiIn, CiOut, JobContext, Trigger, TriggerEvent


def ci(i: CiIn) -> ActionResult[CiOut]:
    line, triggers = i["line"], rows.triggers()
    if line not in triggers:
        raise ApiError(msg("row_unknown", line, ", ".join(triggers)))
    row, job = triggers[line], _job()
    event = job.get("event")
    if event is None or not _suits(line, row, event) or ("change" in job and not labelled(job)):
        return {"status": "success", "data": {"skipped": True}}
    apps.prepare()
    workflow = rows.workflow(line, row)
    state = workflows.start(workflow, rows.inputs(line, row, _given(job, event)), source=f"ci:{job['job']}", attended=False,
                            agent=config.settings("cicd").get("agent"), stage=row.get("stage"), skip=row.get("skip", ()))
    # Запуск без человека сам не ждет: waiting - обычный конец задания.
    if state in ("succeeded", "waiting"):
        return {"status": "success", "data": {"skipped": False}}
    return {"status": "failure", "findings": [
        {"ruleId": "cicd/ci", "message": {"text": msg("run_not_succeeded", workflow, state)}}]}


def _job() -> JobContext:
    """Returns the context of a job that may have secrets."""
    job: JobContext = ask("cicd.context", {})
    if not job["trusted"]:
        raise ApiError(msg("job_untrusted", job["job"]))
    return job


def _suits(line: str, row: Trigger, event: TriggerEvent) -> bool:
    """Tells whether an event starts a row."""
    if event["on"] == "dispatch":
        return event["row"] == line
    if row["on"] == "label" and event["on"] == "label":
        return row["label"] == event["label"]
    if event["on"] == "mention":
        return row["on"] == "mention" and event["mention"] in _mentions()
    return row["on"] == event["on"]


def _given(job: JobContext, event: TriggerEvent) -> dict[str, Any]:
    """Returns the inputs an event gives."""
    if event["on"] in ("manual", "dispatch"):
        return dict(event["inputs"])
    if event["on"] not in ("label", "mention"):
        return {}
    given = {"change": job.get("change"), "issue": event.get("issue"), "comment": event.get("comment")}
    return {name: value for name, value in given.items() if value is not None}


# Агент не выбран - годится обращение любого: о выборе скажет запуск.
def _mentions() -> set[str]:
    """Returns how the agent of CI is mentioned."""
    agent = config.settings("cicd").get("agent")
    return {data["capabilities"]["mention"] for name, data in config.extensions("agents").items()
            if agent in (None, name, name.partition(".")[2])}
