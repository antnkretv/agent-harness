"""Code of the extension tracker.jira."""

import time
from collections.abc import Callable, Iterable, Iterator
from itertools import islice
from typing import Any

from core.api import ActionResult, InitIn, InitOut, context
from core.api.types import ApiError, Empty
from modules.tracker.types import (
    AssignIn, CommentIn, CommentOut, CreateIn, FindIn, FindOrCreateIn, FindOrCreateOut, FindOut, Issue, IssueData, IssueRef,
    LinkChangeIn, SetDataIn, SetStatusIn, UpdateIn,
)

from .issues import api, comments, fields, setup, statuses
from .messages import msg

_FIELDS = "summary,description,labels,status,assignee,issuetype,priority,components"
_DATA = "ah"
_RECENT = 100
_PAUSES = (1, 2)


def get_issue(i: IssueRef) -> ActionResult[Issue]:
    """Returns an issue with its comments."""
    item = api.request("GET", f"{api.path(i['key'])}?fields={_FIELDS}&expand=changelog")
    found = item["fields"]
    issue: Issue = {"key": i["key"], "url": _ref(i["key"])["url"], "title": found["summary"],
                    "body": found["description"] or "", "status": statuses.read(found["status"]),
                    "type": found["issuetype"]["name"], "labels": found["labels"],
                    "assignees": [api.account(found["assignee"])] if found["assignee"] else [],
                    "comments": comments.shown(i["key"])}
    if found.get("priority"):
        issue["priority"] = found["priority"]["name"]
    if found.get("components"):
        issue["area"] = found["components"][0]["name"]
    if (human := _edited_by_human(item["changelog"]["histories"])) is not None:
        issue["editedByHuman"] = human
    return {"status": "success", "data": issue}


def find(i: FindIn) -> ActionResult[FindOut]:
    """Returns issues that match every filter."""
    status = statuses.readable(i["status"]) if "status" in i else None
    clauses = [f"labels = {api.quoted(i['label'])}"] if i.get("label") else []
    if i.get("text"):
        phrase = api.quoted(api.quoted(i["text"]))   # кавычки внутри - поиск фразы целиком
        clauses.append(f"(summary ~ {phrase} OR description ~ {phrase})")
    if status:
        clauses.append(statuses.clause(status))
    return {"status": "success", "data": {"issues": [
        _ref(item["key"]) for item in _search(*clauses) if status in (None, statuses.read(item["fields"]["status"]))]}}


# Повтор узнает задачу, которую создал прошлый вызов, по автору, заголовку и тексту.
def create(i: CreateIn) -> ActionResult[IssueRef]:
    """Creates an issue."""
    text = _plain(fields.title(i["title"])), _plain(i["body"])

    def same() -> Iterator[dict[str, Any]]:
        return (item for item in islice(_search("creator = currentUser()"), _RECENT)
                if statuses.read(item["fields"]["status"]) != "closed"
                and (_plain(item["fields"]["summary"]), _plain(item["fields"]["description"])) == text)

    found = _written(same)
    return {"status": "success", "data": _ref(found[0]["key"] if found else _create(i, []))}


def update(i: UpdateIn) -> ActionResult[Empty]:
    """Changes the given fields of an issue."""
    changed: dict[str, Any] = fields.of_title(i["title"]) if "title" in i else {}
    if "body" in i:
        changed["description"] = i["body"]
    api.request("PUT", api.path(i["key"]), {
        "fields": changed, "update": {"labels": [{"add": label} for label in i.get("labels", [])]}})
    return {"status": "success", "data": {}}


# Два вызова рядом могли создать две задачи: дальше идет открытая, из равных - первая.
def find_or_create(i: FindOrCreateIn) -> ActionResult[FindOrCreateOut]:
    """Returns the issue of a key and creates or reopens it if needed."""
    label = fields.key_label(i["dedupKey"])
    found = [(statuses.read(item["fields"]["status"]) == "closed", int(item["key"].rpartition("-")[2]), item["key"])
             for item in _written(lambda: _search(f"labels = {api.quoted(label)}"))]
    if not found:
        made = _create(i["create"], [fields.KIT, label])
        return {"status": "success", "data": {"issue": _ref(made), "created": True, "reopened": False}}
    closed, _, key = min(found)
    if closed:
        set_status({"key": key, "status": "reopened"})
    return {"status": "success", "data": {"issue": _ref(key), "created": False, "reopened": closed}}


def comment(i: CommentIn) -> ActionResult[CommentOut]:
    """Publishes a comment by a template."""
    return {"status": "success", "data": comments.publish(i["key"], context.render(i["template"], i["slots"]), i.get("marker"))}


# Статус Jira меняет только переход процесса проекта.
def set_status(i: SetStatusIn) -> ActionResult[Empty]:
    """Moves an issue to a status."""
    status = api.request("GET", f"{api.path(i['key'])}?fields=status")["fields"]["status"]
    now = statuses.read(status)
    if now != statuses.readable(i["status"]) and (i["status"] != "reopened" or now == "closed"):
        found = api.request("GET", api.path(i["key"], "transitions"))["transitions"]
        transition = statuses.transition(found, i["status"])
        if transition is None:
            names = ", ".join(item["to"]["name"] for item in found)
            raise ApiError(msg("jira_no_transition", i["key"], status["name"], statuses.named(i["status"]), names))
        api.request("POST", api.path(i["key"], "transitions"), {"transition": {"id": transition}})
    return {"status": "success", "data": {}}


def assign(i: AssignIn) -> ActionResult[Empty]:
    """Sets the assignee."""
    api.request("PUT", api.path(i["key"], "assignee"), {"accountId" if api.cloud() else "name": i.get("user") or api.login()})
    return {"status": "success", "data": {}}


# Ссылку с тем же globalId Jira обновляет, а не добавляет.
def link_change(i: LinkChangeIn) -> ActionResult[Empty]:
    """Links a change to an issue."""
    url = i["changeUrl"]
    api.request("POST", api.path(i["key"], "remotelink"), {"globalId": url, "object": {"url": url, "title": url}})
    return {"status": "success", "data": {}}


def get_data(i: IssueRef) -> ActionResult[IssueData]:
    """Returns the data of the kit."""
    try:
        data = api.request("GET", api.path(i["key"], "properties", _DATA))["value"]
    except api.Refused as refused:
        if refused.status != 404:
            raise
        api.request("GET", f"{api.path(i['key'])}?fields=status")   # 404 и у задачи, которой нет
        data = {}
    return {"status": "success", "data": {"data": data}}


def set_data(i: SetDataIn) -> ActionResult[Empty]:
    """Replaces the data of the kit."""
    api.request("PUT", api.path(i["key"], "properties", _DATA), i["data"])
    return {"status": "success", "data": {}}


def init(i: InitIn) -> ActionResult[InitOut]:
    """Asks for the server and the project."""
    return {"status": "success", "data": setup.answers(i)}


def _ref(key: str) -> IssueRef:
    return {"key": key, "url": f"{api.server()}/browse/{key}"}


# От имени владельца токена пишут и он сам, и комплект, поэтому его правка - неизвестно чья. Порядок записей истории у
# Cloud и Data Center разный.
def _edited_by_human(histories: list[dict[str, Any]]) -> bool | None:
    edits = [entry for entry in histories if any(item["field"] in ("summary", "description") for item in entry["items"])]
    author = max(edits, key=lambda entry: int(entry["id"])).get("author") if edits else None
    if not author:
        return None
    if author.get("accountType") == "app":
        return False
    return True if api.account(author) != api.login() else None


def _search(*clauses: str) -> Any:
    project = f"project = {api.quoted(api.settings()['project'])}"
    return api.search(f"{' AND '.join((project, *clauses))} ORDER BY created DESC", _FIELDS)


def _plain(text: str | None) -> str:
    return (text or "").replace("\r\n", "\n").strip()


# Поиск Jira Cloud показывает новую задачу с задержкой, а повтор после обрыва идет сразу.
def _written(search: Callable[[], Iterable[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Returns issues of a search, which an earlier call may have just created."""
    for pause in _PAUSES if api.cloud() else ():
        if found := list(search()):
            return found
        time.sleep(pause)
    return list(search())


def _create(i: CreateIn, labels: list[str]) -> str:
    made = api.request("POST", "issue", {"fields": fields.created(i["title"], i["body"], [*labels, *i.get("labels", [])])})
    return str(made["key"])
