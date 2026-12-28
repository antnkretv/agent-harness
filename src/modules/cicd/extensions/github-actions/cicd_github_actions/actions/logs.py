"""cicd.logs of GitHub Actions: state directories of the jobs of a PR and of its issues."""

import io
import os
import tempfile
import zipfile
from collections.abc import Iterator
from typing import Any

from core.api import ActionResult
from engine.api.types import LogsIn, LogsOut, RemoteState

from ..api import client
from ..events import payload
from ..files import runs


# Задание ah-run.yml печатает журнал своего запуска шагом без токена.
def logs(i: LogsIn) -> ActionResult[LogsOut]:
    if f"/{payload.RUN_FILE}@" in os.environ.get("GITHUB_WORKFLOW_REF", ""):
        return {"status": "success", "data": {"states": []}}
    numbers = dict.fromkeys(number for pull in _pulls(i) for number in (str(pull["number"]), *payload.linked(pull)))
    states = [_downloaded(row, item) for row in runs.triggers() for number in numbers
              for item in client.items("actions/artifacts", "artifacts", name=f"ah-{row}-{number}") if not item["expired"] and _ours(item)]
    return {"status": "success", "data": {"states": states}}


# Запуск, который открыл PR, шел по задаче.
def _pulls(i: LogsIn) -> Iterator[Any]:
    """Returns the PRs of the task."""
    if "change" in i:
        yield client.get(f"pulls/{i['change']}")
    elif "branch" in i:
        yield from client.items("pulls", state="all", head=f"{client.repo().partition('/')[0]}:{i['branch']}")


def _downloaded(row: str, artifact: Any) -> RemoteState:
    data = client.answer("GET", f"actions/artifacts/{artifact['id']}/zip")["body"]
    place = tempfile.mkdtemp(prefix="ah-logs-")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(place)
    return {"source": f"ci:{row}/{artifact['workflow_run']['id']}", "path": place}


# Workflow из PR, ручной запуск чужой ветки и выпуск чужого тега могут оставить артефакт с тем же именем. Номера PR у
# запуска по выпуску нет.
def _ours(artifact: Any) -> bool:
    """Tells whether a trusted job of ah-run.yml has kept an artifact."""
    run = client.get(f"actions/runs/{artifact['workflow_run']['id']}")
    return run["path"].partition("@")[0] == payload.RUN_FILE and run["event"] in payload.EVENTS and run["event"] != "release" and (
        run["event"] != "workflow_dispatch" or run["head_branch"] == client.default_branch())
