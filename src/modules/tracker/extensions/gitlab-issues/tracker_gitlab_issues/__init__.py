"""Code of the extension tracker.gitlab-issues."""

from itertools import islice
from typing import Any

from core.api import ActionResult, InitIn, InitOut, context
from core.api.types import ApiError, Empty
from modules.tracker.types import (
    AssignIn, CommentIn, CommentOut, CreateIn, FindIn, FindOrCreateIn, FindOrCreateOut, FindOut, Issue, IssueData, IssueRef,
    LinkChangeIn, SetDataIn, SetStatusIn, TitleVars, UpdateIn,
)

from .issues import api, comments, fields, markdown, setup
from .issues.marks import mark, marked, visible
from .messages import msg

_RECENT = 100


def get_issue(i: IssueRef) -> ActionResult[Issue]:
    """Returns an issue with its comments."""
    item, notes = api.request("GET", api.path(i["key"])), comments.notes(i["key"])
    issue: Issue = {"key": i["key"], "url": item["web_url"], "title": item["title"], "body": _body(item),
                    "status": fields.status(item), "labels": item["labels"],
                    "assignees": [person["username"] for person in item["assignees"]], "comments": comments.shown(notes)}
    if (value := fields.field(item["labels"], "type")) is not None:
        issue["type"] = value
    if (value := fields.field(item["labels"], "priority")) is not None:
        issue["priority"] = value
    if (value := fields.field(item["labels"], "area")) is not None:
        issue["area"] = value
    if (human := comments.edited_by_human(notes)) is not None:
        issue["editedByHuman"] = human
    return {"status": "success", "data": issue}


# Своего состояния "переоткрыта" у задачи нет: такая задача открыта.
def find(i: FindIn) -> ActionResult[FindOut]:
    """Returns issues that match every filter."""
    status = "open" if i.get("status") == "reopened" else i.get("status")
    query = {"state": "closed" if status == "closed" else "opened" if status else "all"}
    if labels := [*([i["label"]] if i.get("label") else []), *([fields.IN_PROGRESS] if status == "in-progress" else [])]:
        query["labels"] = ",".join(labels)
    if i.get("text"):
        query |= {"search": i["text"], "in": "title,description"}
    return {"status": "success", "data": {"issues": [
        _ref(item) for item in api.pages(api.path(), **query) if status in (None, fields.status(item))]}}


# Повтор узнает задачу, которую создал прошлый вызов, по автору, заголовку и тексту.
def create(i: CreateIn) -> ActionResult[IssueRef]:
    """Creates an issue."""
    title = fields.title(i["title"])
    for item in islice(api.pages(api.path(), state="opened", scope="created_by_me"), _RECENT):
        if item["title"] == title and _body(item) == visible(i["body"]):
            return {"status": "success", "data": _ref(item)}
    return {"status": "success", "data": _ref(_create(i, []))}


def update(i: UpdateIn) -> ActionResult[Empty]:
    """Changes the given fields of an issue."""
    item = api.request("GET", api.path(i["key"]))
    changed: dict[str, Any] = {}
    if "title" in i:
        changed["title"] = fields.title(i["title"])
    if "body" in i:
        changed["description"] = _sent(i["body"], marked(item["description"] or "", "key"))
    if "labels" in i or "title" in i:
        title: TitleVars = i["title"] if "title" in i else {"Summary": ""}
        added = [*i.get("labels", []), *fields.of_title(title)]
        removed = [label for label in fields.replaced(item["labels"], title) if label not in added]
        changed |= {name: ",".join(labels) for name, labels in (("add_labels", added), ("remove_labels", removed)) if labels}
    if changed:
        api.request("PUT", api.path(i["key"]), changed)
    return {"status": "success", "data": {}}


# Два вызова рядом могли создать две задачи: дальше идет открытая, из равных - первая.
def find_or_create(i: FindOrCreateIn) -> ActionResult[FindOrCreateOut]:
    """Returns the issue of a key and creates or reopens it if needed."""
    key = i["dedupKey"]
    found = [item for item in api.pages(api.path(), state="all", labels=fields.KIT)
             if marked(item["description"] or "", "key") == key]
    if not found:
        made = _create(i["create"], [fields.KIT], key)
        return {"status": "success", "data": {"issue": _ref(made), "created": True, "reopened": False}}
    item = min(found, key=lambda item: (item["state"] == "closed", item["iid"]))
    closed = item["state"] == "closed"
    if closed:
        set_status({"key": str(item["iid"]), "status": "reopened"})
    return {"status": "success", "data": {"issue": _ref(item), "created": False, "reopened": closed}}


def comment(i: CommentIn) -> ActionResult[CommentOut]:
    """Publishes a comment by a template."""
    return {"status": "success", "data": comments.publish(i["key"], context.render(i["template"], i["slots"]), i.get("marker"))}


def set_status(i: SetStatusIn) -> ActionResult[Empty]:
    """Moves an issue to a status."""
    item = api.request("GET", api.path(i["key"]))
    now, wanted = fields.status(item), "open" if i["status"] == "reopened" else i["status"]
    if now != wanted and (i["status"] != "reopened" or now == "closed"):
        changed: dict[str, Any] = {"add_labels" if wanted == "in-progress" else "remove_labels": fields.IN_PROGRESS}
        if "closed" in (now, wanted):
            changed["state_event"] = "close" if wanted == "closed" else "reopen"
        api.request("PUT", api.path(i["key"]), changed)
    return {"status": "success", "data": {}}


# На бесплатном тарифе у задачи один исполнитель, лишнего GitLab молча пропускает.
def assign(i: AssignIn) -> ActionResult[Empty]:
    """Adds an assignee."""
    given = [person["id"] for person in api.request("GET", api.path(i["key"]))["assignees"]]
    name = i.get("user")
    found = list(api.pages("users", username=name)) if name else [api.request("GET", "user")]
    if not found:
        raise ApiError(msg("gitlab_issues_no_user", name))
    user = found[0]
    if user["id"] not in given:
        item = api.request("PUT", api.path(i["key"]), {"assignee_ids": [*given, user["id"]]})
        if user["id"] not in (person["id"] for person in item["assignees"]):
            raise ApiError(msg("gitlab_issues_not_assigned", user["username"], i["key"]))
    return {"status": "success", "data": {}}


# MR своего проекта GitLab связывает с задачей сам по Closes и Refs.
def link_change(i: LinkChangeIn) -> ActionResult[Empty]:
    """Links a change of another project in a note."""
    url = i["changeUrl"]
    if not url.lower().startswith(f"{api.server()}/{api.project()}/".lower()):
        comments.publish(i["key"], msg("gitlab_issues_change", url), url)
    return {"status": "success", "data": {}}


def get_data(i: IssueRef) -> ActionResult[IssueData]:
    """Returns the data of the kit."""
    return {"status": "success", "data": {"data": comments.data(i["key"])}}


def set_data(i: SetDataIn) -> ActionResult[Empty]:
    """Replaces the data of the kit."""
    comments.set_data(i["key"], i["data"])
    return {"status": "success", "data": {}}


def init(i: InitIn) -> ActionResult[InitOut]:
    """Asks for the project that origin does not name."""
    return {"status": "success", "data": setup.answers(i)}


def _body(item: dict[str, Any]) -> str:
    return markdown.read(visible(item["description"] or ""))


def _ref(item: dict[str, Any]) -> IssueRef:
    return {"key": str(item["iid"]), "url": item["web_url"]}


def _create(i: CreateIn, labels: list[str], key: str | None = None) -> dict[str, Any]:
    made: dict[str, Any] = api.request("POST", api.path(), {
        "title": fields.title(i["title"]), "description": _sent(i["body"], key),
        "labels": ",".join([*labels, *i.get("labels", []), *fields.of_title(i["title"])])})
    return made


def _sent(body: str, key: str | None) -> str:
    text = markdown.sent(body)
    return text if key is None else f"{text.rstrip()}\n\n{mark('key', key)}"
