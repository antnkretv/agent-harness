"""Actions over an MR."""

import re
import time
from collections.abc import Mapping
from typing import Any, Literal
from urllib.parse import urlencode

from core.api import ActionResult, EmittedEvent, process
from core.api.types import ActionFailure, ApiError, Empty
from modules.git.repo import message, texts
from modules.git.types import (
    Change, ChangeRef, CloseChangeIn, GetChangeIn, LabelIn, MergeIn, MergeOut, OpenChangeIn, OpenChangeOut, SetBaseIn,
)

from ..hosting import markdown, notes
from ..hosting.client import Client
from ..messages import msg

_DRAFT = re.compile(r"^(?:\s*(?:draft:|\[draft\]|\(draft\)|wip:)\s*)+", re.IGNORECASE)
_CHECKING = ("unchecked", "checking", "preparing", "approvals_syncing")
_PAUSES = (0, 1, 2, 4, 8, 15)


def get_change(i: GetChangeIn) -> ActionResult[Change]:
    client = Client()
    given: Mapping[str, Any] = i
    number = given.get("number")
    if number is None:
        branch = given.get("branch") or _branch()
        found = _of_branch(client, branch, "all")
        if not found:
            return _failure("get-change", msg("gitlab_no_change", branch))
        number = found["iid"]
    request = client.call("GET", f"/merge_requests/{number}")
    said = notes.read(client, number)
    data: Change = {
        "number": number, "url": request["web_url"], "state": _state(request), "draft": bool(request["draft"]),
        "labels": request["labels"], "base": request["target_branch"], "head": request["source_branch"], "headSha": request["sha"],
        "files": [item["old_path"] if item.get("deleted_file") else item["new_path"]
                  for item in client.pages(f"/merge_requests/{number}/diffs")],
        "body": markdown.read(request["description"] or ""),
        "comments": [notes.comment(item) for item in said if not notes.VERDICT.search(item["body"])],
        "reviews": [notes.comment(item) for item in said if notes.VERDICT.search(item["body"])],
        "threads": notes.threads(client, number)}
    if data["state"] == "merged":
        data["mergeSha"] = _merge_sha(request)
    if issue := texts.issue(data["body"]):
        data["issue"] = issue
    return {"status": "success", "data": data}


def open_change(i: OpenChangeIn) -> ActionResult[OpenChangeOut]:
    client = Client()
    issue = i.get("issue", "")
    link = i.get("link", "Closes") if issue else ""
    request = client.call("GET", f"/merge_requests/{i['number']}") if "number" in i else _of_branch(client, i["branch"], "opened")
    if request and _state(request) != "open":
        return {"status": "success", "data": {"number": request["iid"], "url": request["web_url"], "created": False,
                                              "state": _state(request), "link": link}}
    created = not request
    body = texts.fill("change-body", {**i["slots"], "IssueLink": link, "IssueKey": texts.reference(issue)})
    if request:
        body = texts.with_blocks_of(body, markdown.read(request["description"] or ""))
    draft = request["draft"] if request else i["draft"]
    text = {"title": f"Draft: {i['title']}" if draft else i["title"], "description": markdown.written(body), "target_branch": i["base"]}
    if request:
        client.call("PUT", f"/merge_requests/{request['iid']}", text)
    else:
        request = client.call("POST", "/merge_requests", {**text, "source_branch": i["branch"], "labels": client.settings["label"]})
    number, url = request["iid"], request["web_url"]
    events: list[EmittedEvent] = [{"type": "git/change.opened", "data": {
        "number": number, "url": url, "branch": i["branch"], "draft": bool(draft)}}] if created else []
    return {"status": "success", "events": events, "data": {"number": number, "url": url, "created": created, "link": link}}


def mark_ready(i: ChangeRef) -> ActionResult[Empty]:
    client, path = Client(), f"/merge_requests/{i['number']}"
    request = client.call("GET", path)
    if request["draft"]:
        client.call("PUT", path, {"title": _DRAFT.sub("", request["title"])})
    return {"status": "success", "data": {}}


def close_change(i: CloseChangeIn) -> ActionResult[Empty]:
    client, number = Client(), i["number"]
    state = _state(client.call("GET", f"/merge_requests/{number}"))
    if state == "merged":
        raise ApiError(msg("gitlab_not_open", number, state))
    if state == "open":
        text = texts.fill("close-change", i["slots"])
        if text in ("", texts.SIGNATURE):
            raise ApiError(msg("gitlab_reason_absent", number))
        notes.post(Client(), number, texts.signed(text))
        client.call("PUT", f"/merge_requests/{number}", {"state_event": "close"})
    return {"status": "success", "data": {}}


def merge(i: MergeIn) -> ActionResult[MergeOut]:
    client, number = Client(), i["number"]
    request = _checked(client, number)
    if _state(request) == "open" and request["sha"] == i["headSha"]:
        # Способ мержа GitLab задает у проекта, в запросе есть только squash.
        if i["method"] == "rebase" and (method := client.call("GET", "")["merge_method"]) != "ff":
            raise ApiError(msg("gitlab_no_rebase", method, number))
        # squash: false в запросе мержа GitLab не читает, а отметка у MR схлопнула бы коммиты.
        if i["method"] != "squash" and request.get("squash"):
            client.call("PUT", f"/merge_requests/{number}", {"squash": False})
        given: dict[str, Any] = {"sha": i["headSha"], "squash": i["method"] == "squash"}
        if given["squash"]:   # сам GitLab берет один заголовок, без строк ветки и задачи
            given["squash_commit_message"] = message.whole(
                request["title"], request["source_branch"], issue=texts.issue(markdown.read(request["description"] or "")) or "")
        try:
            request = client.call("PUT", f"/merge_requests/{number}/merge", given)
        except ApiError as refused:   # мерж мог пройти и при обрыве
            request = _checked(client, number)   # причину отказа называет состояние MR
            if _state(request) == "open" and request["sha"] == i["headSha"]:
                status = request["detailed_merge_status"]
                if not (request["has_conflicts"] or status in ("conflict", "need_rebase")):
                    raise ApiError(msg("gitlab_not_mergeable", number, f"{status}, {refused}")) from None
                return _failure("merge", msg("gitlab_not_mergeable", number, status))
    state = _state(request)
    if state == "closed":
        raise ApiError(msg("gitlab_not_open", number, state))
    if state == "open":
        return _failure("merge", msg("gitlab_head_moved", number, request["sha"], i["headSha"]))
    sha = _merge_sha(request)
    return {"status": "success", "data": {"sha": sha}, "events": [
        {"type": "git/change.merged", "data": {"number": number, "sha": sha, "base": request["target_branch"]}}]}


def set_base(i: SetBaseIn) -> ActionResult[Empty]:
    Client().call("PUT", f"/merge_requests/{i['number']}", {"target_branch": i["base"]})
    return {"status": "success", "data": {}}


def label(i: LabelIn) -> ActionResult[Empty]:
    client, path = Client(), f"/merge_requests/{i['number']}"
    present = client.call("GET", path)["labels"]
    fields = {"add_labels": ",".join(name for name in i["add"] if name not in present),
              "remove_labels": ",".join(name for name in i["remove"] if name in present)}
    if changed := {key: value for key, value in fields.items() if value}:
        client.call("PUT", path, changed)
    return {"status": "success", "data": {}}


def _branch() -> str:
    """Returns the branch of the working copy."""
    done = process.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
    if done["exitCode"] != 0:
        raise ApiError(msg("gitlab_detached"))
    return done["output"].strip()


def _of_branch(client: Client, branch: str, state: str) -> Any:
    """Returns the open MR of a branch or its last one."""
    found = client.pages(f"/merge_requests?{urlencode({'source_branch': branch, 'state': state})}")
    found = [item for item in found if item["source_project_id"] == item["target_project_id"]]   # в форке ветка тезка
    return next((item for item in found if _state(item) == "open"), next(iter(found), None))


def _failure(action: str, text: str) -> ActionFailure:
    return {"status": "failure", "findings": [{"ruleId": f"git.gitlab/{action}", "message": {"text": text}}]}


# locked - GitLab как раз вливает этот MR.
def _state(request: Any) -> Literal["open", "closed", "merged"]:
    state: Literal["closed", "merged"] = request["state"]
    return "open" if request["state"] in ("opened", "locked") else state


# У проекта без коммита мержа влитое - squash или сама голова.
def _merge_sha(request: Any) -> str:
    return str(request["merge_commit_sha"] or request.get("squash_commit_sha") or request["sha"])


# После push и смены черновика GitLab проверяет MR в фоне и до конца проверки мерж отклоняет.
def _checked(client: Client, number: int) -> Any:
    """Returns an MR once GitLab knows whether it merges."""
    for pause in _PAUSES:
        time.sleep(pause)
        request = client.call("GET", f"/merge_requests/{number}")
        if request["state"] != "locked" and (_state(request) != "open" or request["detailed_merge_status"] not in _CHECKING):
            break
    return request
