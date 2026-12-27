"""Code of the extension tracker.github-issues."""

import json
from itertools import islice
from typing import Any
from urllib.parse import quote

from core.api import ActionResult, InitIn, InitOut, context
from core.api.types import ApiError, Empty
from modules.tracker.types import (
    AssignIn, CommentIn, CommentOut, CreateIn, FindIn, FindOrCreateIn, FindOrCreateOut, FindOut, Issue, IssueData, IssueRef,
    LinkChangeIn, SetDataIn, SetStatusIn, TitleVars, UpdateIn,
)

from .issues import api, comments, fields, setup
from .issues.edits import edited_by_human
from .issues.marks import mark, marked, visible
from .messages import msg

_RECENT = 100


def get_issue(i: IssueRef) -> ActionResult[Issue]:
    """Returns an issue with its comments."""
    item = _read(i["key"])
    labels = fields.names(item)
    issue: Issue = {"key": i["key"], "url": item["html_url"], "title": item["title"], "body": visible(item["body"] or ""),
                    "status": fields.status(item), "labels": labels,
                    "assignees": [person["login"] for person in item["assignees"]], "comments": comments.shown(i["key"])}
    if (value := fields.field(labels, "type")) is not None:
        issue["type"] = value
    if (value := fields.field(labels, "priority")) is not None:
        issue["priority"] = value
    if (value := fields.field(labels, "area")) is not None:
        issue["area"] = value
    if (human := edited_by_human(i["key"])) is not None:
        issue["editedByHuman"] = human
    return {"status": "success", "data": issue}


# Своего состояния "переоткрыта" у задачи нет: такая задача открыта.
def find(i: FindIn) -> ActionResult[FindOut]:
    """Returns issues that match every filter."""
    status = "open" if i.get("status") == "reopened" else i.get("status")
    state = "closed" if status == "closed" else "open" if status else ""
    labels = [*([i["label"]] if i.get("label") else []), *([fields.IN_PROGRESS] if status == "in-progress" else [])]
    if i.get("text"):
        words = [f"repo:{api.repo()} is:issue in:title,body {_quoted(i['text'])}",
                 *(f"label:{_quoted(label)}" for label in labels), *([f"state:{state}"] if state else [])]
        items = api.pages("search/issues", q=" ".join(words))
    else:
        items = api.pages(api.path(), state=state or "all", **({"labels": ",".join(labels)} if labels else {}))
    return {"status": "success", "data": {"issues": [
        _ref(item) for item in items if "pull_request" not in item and status in (None, fields.status(item))]}}


# Повтор узнает задачу, которую создал прошлый вызов, по автору, заголовку и тексту.
def create(i: CreateIn) -> ActionResult[IssueRef]:
    """Creates an issue."""
    title = fields.title(i["title"])
    for item in islice(api.pages(api.path(), state="open", creator=api.login()), _RECENT):
        if "pull_request" not in item and item["title"] == title and visible(item["body"] or "") == visible(i["body"]):
            return {"status": "success", "data": _ref(item)}
    return {"status": "success", "data": _ref(_create(i, []))}


def update(i: UpdateIn) -> ActionResult[Empty]:
    """Changes the given fields of an issue."""
    item = _read(i["key"])
    changed: dict[str, Any] = {}
    if "title" in i:
        changed["title"] = fields.title(i["title"])
    if "body" in i:
        changed["body"] = _keyed(i["body"], marked(item["body"] or "", "key"))
    title: TitleVars = i["title"] if "title" in i else {"Summary": ""}
    added = [*i.get("labels", []), *fields.of_title(title)]
    same = {label.lower() for label in added}   # регистр меток GitHub не различает
    _label(i["key"], added, [label for label in fields.replaced(fields.names(item), title) if label.lower() not in same])
    if changed:
        api.request("PATCH", api.path(i["key"]), changed)
    return {"status": "success", "data": {}}


# Список по метке новую задачу показывает сразу, а поиск GitHub - с задержкой. Два вызова рядом могли создать две
# задачи: дальше идет открытая, из равных - первая.
def find_or_create(i: FindOrCreateIn) -> ActionResult[FindOrCreateOut]:
    """Returns the issue of a key and creates or reopens it if needed."""
    key = i["dedupKey"]
    found = [item for item in api.pages(api.path(), state="all", labels=fields.KIT)
             if "pull_request" not in item and marked(item["body"] or "", "key") == key]
    if not found:
        made = _create(i["create"], [fields.KIT], key)
        return {"status": "success", "data": {"issue": _ref(made), "created": True, "reopened": False}}
    item = min(found, key=lambda item: (item["state"] == "closed", item["number"]))
    closed = item["state"] == "closed"
    if closed:
        set_status({"key": str(item["number"]), "status": "reopened"})
    return {"status": "success", "data": {"issue": _ref(item), "created": False, "reopened": closed}}


def comment(i: CommentIn) -> ActionResult[CommentOut]:
    """Publishes a comment by a template."""
    return {"status": "success", "data": comments.publish(i["key"], context.render(i["template"], i["slots"]), i.get("marker"))}


def set_status(i: SetStatusIn) -> ActionResult[Empty]:
    """Moves an issue to a status."""
    item = _read(i["key"])
    now, wanted = fields.status(item), "open" if i["status"] == "reopened" else i["status"]
    if now != wanted and (i["status"] != "reopened" or now == "closed"):
        held = [label for label in fields.names(item) if label.lower() == fields.IN_PROGRESS]
        if wanted == "in-progress":
            _label(i["key"], [fields.IN_PROGRESS], [])
        else:
            _label(i["key"], [], held)
        if "closed" in (now, wanted):
            api.request("PATCH", api.path(i["key"]), {"state": "closed" if wanted == "closed" else "open"})
    return {"status": "success", "data": {}}


# Того, кого назначить нельзя, GitHub молча пропускает.
def assign(i: AssignIn) -> ActionResult[Empty]:
    """Adds an assignee."""
    user = i.get("user") or api.login()
    item = api.request("POST", api.path(i["key"], "assignees"), {"assignees": [user]})
    if user.lower() not in (person["login"].lower() for person in item["assignees"]):
        raise ApiError(msg("github_issues_not_assigned", user, i["key"]))
    return {"status": "success", "data": {}}


# PR своего репозитория GitHub связывает с задачей сам по Closes и Refs.
def link_change(i: LinkChangeIn) -> ActionResult[Empty]:
    """Links a change of another repository in a comment."""
    url = i["changeUrl"]
    if not url.lower().startswith(f"{api.server()}/{api.repo()}/".lower()):
        comments.publish(i["key"], msg("github_issues_change", url), url)
    return {"status": "success", "data": {}}


def get_data(i: IssueRef) -> ActionResult[IssueData]:
    """Returns the data of the kit."""
    return {"status": "success", "data": {"data": comments.data(i["key"])}}


def set_data(i: SetDataIn) -> ActionResult[Empty]:
    """Replaces the data of the kit."""
    comments.set_data(i["key"], i["data"])
    return {"status": "success", "data": {}}


def init(i: InitIn) -> ActionResult[InitOut]:
    """Asks for the repository that origin does not name."""
    return {"status": "success", "data": setup.answers(i)}


def _read(key: str) -> dict[str, Any]:
    item: dict[str, Any] = api.request("GET", api.path(key))
    if "pull_request" in item:
        raise ApiError(msg("github_issues_not_issue", key, api.repo()))
    return item


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _ref(item: dict[str, Any]) -> IssueRef:
    return {"key": str(item["number"]), "url": item["html_url"]}


def _create(i: CreateIn, labels: list[str], key: str | None = None) -> dict[str, Any]:
    made: dict[str, Any] = api.request("POST", api.path(), {
        "title": fields.title(i["title"]), "body": _keyed(i["body"], key),
        "labels": [*labels, *i.get("labels", []), *fields.of_title(i["title"])]})
    return made


def _keyed(body: str, key: str | None) -> str:
    return body if key is None else f"{body.rstrip()}\n\n{mark('key', key)}"


# Замена списка целиком стерла бы метку, которую человек поставил рядом.
def _label(key: str, added: list[str], removed: list[str]) -> None:
    if added:
        api.request("POST", api.path(key, "labels"), {"labels": added})
    for label in removed:
        api.request("DELETE", api.path(key, "labels", quote(label, safe="")))
