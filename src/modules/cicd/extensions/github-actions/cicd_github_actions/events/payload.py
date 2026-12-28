"""Event of a job of GitHub Actions."""

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.api.types import ApiError

from modules.cicd.types import TriggerEvent

from ..files import runs
from ..messages import msg

RUN_FILE = ".github/workflows/ah-run.yml"

EVENTS = ("pull_request_target", "issue_comment", "issues", "schedule", "release", "workflow_dispatch")
"""Events of ah-run.yml, on others GitHub may take the file from a PR."""

_MEMBERS = ("OWNER", "MEMBER", "COLLABORATOR")
_ISSUE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs):?\s+(?:#(\d+)|([A-Z][A-Z0-9_]+-\d+))\b", re.IGNORECASE)


def name() -> str:
    """Returns the name of the event that started the job."""
    found = os.environ.get("GITHUB_EVENT_NAME")
    if not found:
        raise ApiError(msg("github_not_in_job"))
    return found


def read() -> dict[str, Any]:
    """Returns the payload of the event."""
    try:
        found: dict[str, Any] = json.loads(Path(os.environ.get("GITHUB_EVENT_PATH", "")).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ApiError(str(error)) from None
    return found


def in_run_file() -> bool:
    """Tells whether the job is one of ah-run.yml."""
    return os.environ.get("GITHUB_WORKFLOW_REF", "").partition("@")[0].endswith(f"/{RUN_FILE}")


# Файл запусков берет код ветки по умолчанию при любом событии. Ручной запуск на другой ветке исполняет файл этой ветки,
# задание проекта на pull_request_target может исполнить код PR.
def trusted(payload: Mapping[str, Any]) -> bool:
    """Tells whether the job is one of ah-run.yml from the default branch."""
    if not in_run_file() or name() not in EVENTS:
        return False
    ref = os.environ["GITHUB_WORKFLOW_REF"].partition("@")[2]
    default = (payload.get("repository") or {}).get("default_branch")
    return name() != "workflow_dispatch" or ref == f"refs/heads/{default}"


def event(payload: Mapping[str, Any]) -> TriggerEvent | None:
    """Returns the event of a triggers row, nothing for an event that starts no row."""
    kind = name()
    author = (payload.get("sender") or {}).get("login") or ""
    if kind == "pull_request_target" and payload.get("action") == "labeled":
        pull = payload["pull_request"]
        return _related({"on": "label", "label": payload["label"]["name"], "author": author}, linked(pull))
    if kind in ("issue_comment", "issues"):
        return _mention(payload)
    if kind == "workflow_dispatch":
        return _by_hand(payload.get("inputs") or {}, author)
    if kind == "schedule":
        return {"on": "schedule"}
    return {"on": "release", "author": author} if kind == "release" else None


def linked(change: Mapping[str, Any]) -> list[str]:
    """Returns the issues the text of a PR closes or refers to."""
    return [number or key.upper() for number, key in _ISSUE.findall(change.get("body") or "")]


def _related(event: TriggerEvent, issues: list[str]) -> TriggerEvent:
    """Adds the issue to an event."""
    if issues:
        event["issue"] = issues[0]
    return event


# Обращение начинает строку: в цитате и посреди фразы агента только упоминают.
def _mention(payload: Mapping[str, Any]) -> TriggerEvent | None:
    issue, said = payload["issue"], payload.get("comment") or payload["issue"]
    text, author = said.get("body") or "", said.get("user") or {}
    found = next((one for one in runs.mentions() if re.search(rf"^[ \t]*{re.escape(one)}(?![\w-])", text, re.MULTILINE)), None)
    if found is None or said.get("author_association") not in _MEMBERS or author.get("type") == "Bot":
        return None
    related = linked(issue) if "pull_request" in issue else [str(issue["number"])]
    return _related({"on": "mention", "mention": found, "comment": str(said["id"]) if "comment" in payload else "",
                     "author": author.get("login") or ""}, related)


def _by_hand(inputs: Mapping[str, Any], author: str) -> TriggerEvent:
    if given := inputs.get("ah-dispatch"):
        job = json.loads(given)
        return {"on": "dispatch", "row": job["row"], "inputs": job["inputs"], "author": author}
    return {"on": "manual", "author": author, "inputs": {
        key: str(value) for key, value in inputs.items() if key != "ah-row" and value not in (None, "")}}
