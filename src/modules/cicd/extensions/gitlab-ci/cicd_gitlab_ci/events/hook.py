"""Events a webhook of GitLab brings."""

import json
import re
from collections.abc import Mapping
from typing import Any

from core.api import config

from modules.cicd.types import JobContext, TriggerEvent

from ..api import client
from ..files import runs

_DEVELOPER = 30
_BOT = re.compile(r"_bot(?:_[0-9a-f]+)?$")
_ISSUE = re.compile(r"\b(?:clos(?:e[sd]?|ing)|fix(?:e[sd]|ing)?|resolv(?:e[sd]?|ing)|refs):?\s+(?:#(\d+)|([A-Z][A-Z0-9_]+-\d+))\b", re.IGNORECASE)


# line - строка triggers задания: меток в событии бывает несколько.
def event(hook: Mapping[str, Any], line: str) -> TriggerEvent | None:
    """Returns the event of a triggers row, nothing for an event that starts no row."""
    if hook.get("object_kind") == "merge_request":
        return _label(hook, line)
    return _mention(hook) if hook.get("object_kind") in ("note", "issue") else None


def change(hook: Mapping[str, Any]) -> Any:
    """Returns the MR of an event."""
    return hook["object_attributes"] if hook.get("object_kind") == "merge_request" else hook.get("merge_request")


def context(hook: Mapping[str, Any], data: JobContext) -> None:
    """Adds the MR of an event to the context of the job."""
    if found := change(hook):
        labels = (hook.get("labels") if hook.get("object_kind") == "merge_request" else None) or found.get("labels") or []
        data.update({"change": found["iid"], "base": found["target_branch"], "headSha": found["last_commit"]["id"],
                     "labels": [label["title"] for label in labels]})


# Номера у MR и у задач GitLab свои.
def subjects(hook: Mapping[str, Any]) -> set[tuple[str, str]]:
    """Returns the MR or the issue of an event."""
    if found := change(hook):
        return {("change", str(found["iid"]))}
    issue = hook.get("issue") or (hook.get("object_attributes") if hook.get("object_kind") == "issue" else None)
    return {("issue", str(issue["iid"]))} if issue else set()


def linked(change: Mapping[str, Any]) -> list[str]:
    """Returns the issues the text of an MR closes or refers to."""
    return [number or key.upper() for number, key in _ISSUE.findall(change.get("description") or "")]


# Один и тот же ключ у повторной доставки.
def key(hook: Mapping[str, Any]) -> tuple[Any, ...]:
    """Returns what tells an event from any other."""
    found = hook.get("object_attributes") or {}
    return hook.get("object_kind"), found.get("id"), found.get("iid"), found.get("action"), found.get("updated_at") or found.get("created_at")


def _label(hook: Mapping[str, Any], line: str) -> TriggerEvent | None:
    labels = (hook.get("changes") or {}).get("labels") or {}
    current = labels.get("current") if labels else hook.get("labels") if hook["object_attributes"].get("action") == "open" else []
    before = {label["title"] for label in labels.get("previous") or []}
    added = [label["title"] for label in current or [] if label["title"] not in before]
    if not added:
        return None
    row = runs.triggers().get(line)
    wanted = row["label"] if row and row["on"] == "label" else ""
    return _related({"on": "label", "label": wanted if wanted in added else added[0], "author": _author(hook)}, linked(hook["object_attributes"]))


# Обращение начинает строку: в цитате и посреди фразы агента только упоминают.
def _mention(hook: Mapping[str, Any]) -> TriggerEvent | None:
    said, author = hook["object_attributes"], _author(hook)
    note = hook["object_kind"] == "note"
    if said.get("action", "create") != ("create" if note else "open"):
        return None
    text = (said.get("note") if note else said.get("description")) or ""
    known = [data["capabilities"]["mention"] for data in config.extensions("agents").values()]
    found = next((one for one in known if re.search(rf"^[ \t]*{re.escape(one)}(?![\w-])", text, re.MULTILINE)), None)
    if found is None or _BOT.search(author) or not _member((hook.get("user") or {}).get("id")):
        return None
    pull = change(hook)
    related = linked(pull) if pull else [number for _, number in subjects(hook)]
    return _related({"on": "mention", "mention": found, "comment": str(said["id"]) if note else "", "author": author}, related)


def _related(event: TriggerEvent, issues: list[str]) -> TriggerEvent:
    """Adds the issue to an event."""
    if issues:
        event["issue"] = issues[0]
    return event


def _author(hook: Mapping[str, Any]) -> str:
    return (hook.get("user") or {}).get("username") or ""


def _member(user: Any) -> bool:
    """Tells whether a user may write to the project."""
    found = client.send("GET", f"{client.place()}/members/all/{user}")
    return found["status"] == 200 and int(json.loads(found["body"])["access_level"]) >= _DEVELOPER
