"""Job of GitLab CI and what started it."""

import json
import os
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from core.api.types import ApiError

from modules.cicd.types import TriggerEvent

from ..api import client, pipelines
from ..files import runs
from ..messages import msg
from . import hook as hooks


def source() -> str:
    """Returns what started the pipeline."""
    found = os.environ.get("CI_PIPELINE_SOURCE")
    if not found:
        raise ApiError(msg("gitlab_not_in_job"))
    return found


def row() -> str:
    """Returns the triggers row of the job, empty for a job of the project."""
    found = os.environ.get("CI_JOB_NAME", "").removeprefix("ah-")
    return found if found in runs.triggers() else ""


# Файл запусков берет код защищенной ветки, pipeline MR исполняет код MR.
def trusted() -> bool:
    """Tells whether the job is one of ah-run.yml from a protected branch."""
    return bool(row()) and source() != "merge_request_event" and os.environ.get("CI_COMMIT_REF_PROTECTED") == "true"


# Pipeline по триггеру, который начал не вебхук, события не несет.
def hook() -> dict[str, Any]:
    """Returns the payload of the webhook."""
    place = os.environ.get("TRIGGER_PAYLOAD")
    if source() != "trigger" or not place:
        return {}
    try:
        found = json.loads(Path(place).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ApiError(str(error)) from None
    return found if isinstance(found, dict) else {}


def event(payload: Mapping[str, Any]) -> TriggerEvent | None:
    """Returns the event of a triggers row, nothing for an event that starts no row."""
    author = os.environ.get("GITLAB_USER_LOGIN", "")
    if payload:
        found = hooks.event(payload, row())
        return None if found is None or found["on"] == "mention" and _repeated(payload) else found
    if source() == "schedule":
        return {"on": "schedule"}
    if source() == "web":
        return {"on": "manual", "inputs": runs.typed(os.environ), "author": author}
    if source() == "api" and os.environ.get("AH_ROW"):
        return {"on": "dispatch", "row": os.environ["AH_ROW"], "inputs": json.loads(os.environ.get("AH_INPUTS", "{}")), "author": author}
    return {"on": "release", "author": author} if source() == "push" and os.environ.get("CI_COMMIT_TAG") else None


# Опоздавший ответ GitLab считает отказом и шлет вебхук снова. Повтор метки второго отзыва не даст: готовый отзыв новее
# метки git.submit-review не дублирует.
def _repeated(payload: Mapping[str, Any]) -> bool:
    """Tells whether an earlier pipeline has got the same event."""
    since = _time(payload["object_attributes"]["created_at"]) - timedelta(minutes=1)   # часы серверов GitLab расходятся
    for pipeline in client.items("pipelines", source="trigger", order_by="id", sort="desc"):
        if _time(pipeline["created_at"]) < since:
            return False
        if pipeline["id"] < int(os.environ["CI_PIPELINE_ID"]) and pipeline["status"] not in ("canceled", "skipped"):
            given = pipelines.variables(pipeline["id"]).get("TRIGGER_PAYLOAD")
            if given and hooks.key(json.loads(given)) == hooks.key(payload):
                return True
    return False


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace(" UTC", "+00:00"))
