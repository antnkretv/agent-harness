"""cicd.logs of GitLab CI: state directories of the jobs of an MR and of its issues."""

import io
import json
import tempfile
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

from core.api import ActionResult
from engine.api.types import LogsIn, LogsOut, RemoteState

from ..api import client, pipelines
from ..events import hook
from ..files import runs


def logs(i: LogsIn) -> ActionResult[LogsOut]:
    changes = list(_changes(i))
    wanted = {("change", str(change["iid"])) for change in changes} | {("issue", key) for change in changes for key in hook.linked(change)}
    states = [_downloaded(job) for job in _jobs(changes) if _subjects(job) & wanted]
    return {"status": "success", "data": {"states": states}}


def _changes(i: LogsIn) -> Iterator[Any]:
    """Returns the MRs of the task."""
    if "change" in i:
        yield client.get(f"merge_requests/{i['change']}")
    elif "branch" in i:
        yield from client.items("merge_requests", source_branch=i["branch"])


def _downloaded(job: Any) -> RemoteState:
    data = client.answer("GET", f"jobs/{job['id']}/artifacts")["body"]
    place = tempfile.mkdtemp(prefix="ah-logs-")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(place)
    return {"source": f"ci:{job['name'].removeprefix('ah-')}/{job['id']}", "path": f"{place}/.ah/state"}


# Номера в имени задания нет, поэтому список кончается по времени: MR открывает задание, которое началось незадолго до него.
def _jobs(changes: list[Any]) -> Iterator[Any]:
    """Returns the jobs of the rows that kept their state, new ones first."""
    if changes:
        first = min(map(_time, changes)) - timedelta(days=1)
        for job in client.items("jobs"):
            if _time(job) < first:
                return
            if job["name"].removeprefix("ah-") in runs.triggers() and job.get("artifacts_file"):
                yield job


def _subjects(job: Any) -> set[tuple[str, str]]:
    """Returns the MR or the issue a job worked on."""
    given = pipelines.variables(job["pipeline"]["id"])
    inputs = {**runs.typed(given), **json.loads(given.get("AH_INPUTS", "{}"))}
    return hook.subjects(json.loads(given.get("TRIGGER_PAYLOAD") or "{}")) | {(name, inputs[name]) for name in ("change", "issue") if name in inputs}


def _time(item: Any) -> datetime:
    return datetime.fromisoformat(item["created_at"])
