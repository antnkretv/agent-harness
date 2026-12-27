"""cicd.context of GitHub Actions: the event of the job, its PR and trust."""

import os
from collections.abc import Mapping
from typing import Any

from core.api import ActionResult, config
from core.api.types import Empty

from modules.cicd.types import JobContext

from ..api import client
from ..events import payload


def context(i: Empty) -> ActionResult[JobContext]:
    event = payload.read() if payload.name() else {}
    data: JobContext = {"job": os.environ.get("GITHUB_JOB", ""), "trusted": payload.trusted(event), "labels": [],
                        "base": config.get("base") or (event.get("repository") or {}).get("default_branch") or client.default_branch()}
    if pull := _pull(event):
        data |= {"change": pull["number"], "base": pull["base"]["ref"], "headSha": pull["head"]["sha"],
                 "labels": [label["name"] for label in pull.get("labels") or []]}
    if payload.name() != "pull_request" and (found := payload.event(event)):
        data["event"] = found
    return {"status": "success", "data": data}


# Событие комментария базы и головы PR не несет.
def _pull(event: Mapping[str, Any]) -> Any:
    """Returns the PR of an event."""
    if "pull_request" in event:
        return event["pull_request"]
    issue = event.get("issue") or {}
    return client.get(f"pulls/{issue['number']}") if "pull_request" in issue else None
