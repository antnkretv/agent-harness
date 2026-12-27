"""Actions over a PR."""

import time
from collections.abc import Mapping
from typing import Any, Literal
from urllib.parse import urlencode

from core.api import ActionResult, EmittedEvent, process
from core.api.types import ActionFailure, ApiError, Empty
from modules.git.repo import texts
from modules.git.types import (
    Change, ChangeRef, CloseChangeIn, GetChangeIn, LabelIn, MergeIn, MergeOut, OpenChangeIn, OpenChangeOut, SetBaseIn,
)

from ..hosting import comments, threads
from ..hosting.client import Client, Refused, segment
from ..messages import msg

_READY = "mutation($id: ID!) { markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { isDraft } } }"


def get_change(i: GetChangeIn) -> ActionResult[Change]:
    client = Client()
    given: Mapping[str, Any] = i
    number = given.get("number")
    if number is None:
        branch = given.get("branch") or _branch()
        found = _of_branch(client, branch, "all")
        if not found:
            return _failure("get-change", msg("github_no_change", branch))
        number = found["number"]
    pull = client.call("GET", f"/pulls/{number}")
    data: Change = {
        "number": number, "url": pull["html_url"], "state": _state(pull), "draft": bool(pull["draft"]), "labels": _labels(pull),
        "base": pull["base"]["ref"], "head": pull["head"]["ref"], "headSha": pull["head"]["sha"],
        "files": [item["filename"] for item in client.pages(f"/pulls/{number}/files")], "body": comments.description(pull),
        "comments": comments.read(client, f"/issues/{number}/comments"),
        # Ответ в треде GitHub отдает еще и отзывом без текста.
        "reviews": [item for item in comments.read(client, f"/pulls/{number}/reviews") if item["body"]],
        "threads": threads.threads(client, number)}
    if data["state"] == "merged":
        data["mergeSha"] = pull["merge_commit_sha"]
    if issue := texts.issue(data["body"]):
        data["issue"] = issue
    return {"status": "success", "data": data}


def open_change(i: OpenChangeIn) -> ActionResult[OpenChangeOut]:
    client = Client()
    issue = i.get("issue", "")
    link = i.get("link", "Closes") if issue else ""
    pull = client.call("GET", f"/pulls/{i['number']}") if "number" in i else _of_branch(client, i["branch"], "open")
    if pull and _state(pull) != "open":
        return {"status": "success", "data": {"number": pull["number"], "url": pull["html_url"], "created": False,
                                              "state": _state(pull), "link": link}}
    body = texts.fill("change-body", {**i["slots"], "IssueLink": link, "IssueKey": texts.reference(issue)})
    text = {"title": i["title"], "base": i["base"], "body": texts.with_blocks_of(body, comments.description(pull)) if pull else body}
    created = not pull
    if pull:
        client.call("PATCH", f"/pulls/{pull['number']}", text)
    else:
        pull = client.call("POST", "/pulls", {**text, "head": i["branch"], "draft": i["draft"]})
    number, label_ = pull["number"], client.settings["label"]
    # Обрыв между созданием и меткой оставил бы PR без нее, а метку, которую снял человек, комплект не возвращает.
    if label_ not in _labels(pull) and (created or not comments.labeled(client, number, label_)):
        client.call("POST", f"/issues/{number}/labels", {"labels": [label_]})
    events: list[EmittedEvent] = [{"type": "git/change.opened", "data": {
        "number": number, "url": pull["html_url"], "branch": i["branch"], "draft": bool(pull["draft"])}}] if created else []
    return {"status": "success", "events": events,
            "data": {"number": number, "url": pull["html_url"], "created": created, "link": link}}


def mark_ready(i: ChangeRef) -> ActionResult[Empty]:
    client, number = Client(), i["number"]
    pull = client.call("GET", f"/pulls/{number}")
    if pull["draft"]:
        client.graphql(_READY, {"id": pull["node_id"]}, lambda: client.call("POST", f"/pulls/{number}/ccr/ready_for_review"))
    return {"status": "success", "data": {}}


def close_change(i: CloseChangeIn) -> ActionResult[Empty]:
    client, number = Client(), i["number"]
    state = _state(client.call("GET", f"/pulls/{number}"))
    if state == "merged":
        raise ApiError(msg("github_not_open", number, state))
    if state == "open":
        text = texts.fill("close-change", i["slots"])
        if text in ("", texts.SIGNATURE):
            raise ApiError(msg("github_reason_absent", number))
        comments.post(Client(talk=True), number, texts.signed(text))
        client.call("PATCH", f"/pulls/{number}", {"state": "closed"})
    return {"status": "success", "data": {}}


def merge(i: MergeIn) -> ActionResult[MergeOut]:
    client, number = Client(), i["number"]
    pull = client.call("GET", f"/pulls/{number}")
    if _state(pull) == "open" and pull["head"]["sha"] == i["headSha"]:
        try:
            sha = client.call("PUT", f"/pulls/{number}/merge", {"sha": i["headSha"], "merge_method": i["method"]})["sha"]
            return _merged(pull, sha)
        except ApiError as refused:   # мерж мог пройти и при обрыве
            pull = _checked(client, number)   # причину отказа называет состояние PR
            if _state(pull) == "open" and pull["head"]["sha"] == i["headSha"]:
                if not _behind(pull, str(refused)):
                    raise
                return _failure("merge", msg("github_not_mergeable", number, refused))
    state = _state(pull)
    if state == "merged":
        return _merged(pull, pull["merge_commit_sha"])
    if state == "closed":
        raise ApiError(msg("github_not_open", number, state))
    return _failure("merge", msg("github_head_moved", number, pull["head"]["sha"], i["headSha"]))


def set_base(i: SetBaseIn) -> ActionResult[Empty]:
    Client().call("PATCH", f"/pulls/{i['number']}", {"base": i["base"]})
    return {"status": "success", "data": {}}


def label(i: LabelIn) -> ActionResult[Empty]:
    client, number = Client(), i["number"]
    present = _labels(client.call("GET", f"/pulls/{number}"))
    if add := [name for name in i["add"] if name not in present]:
        client.call("POST", f"/issues/{number}/labels", {"labels": add})
    for name in i["remove"]:
        if name in present:
            try:
                client.call("DELETE", f"/issues/{number}/labels/{segment(name)}")
            except Refused as refused:
                # 404 - метку только что сняли или токену нельзя писать
                if refused.status != 404 or name in _labels(client.call("GET", f"/pulls/{number}")):
                    raise
    return {"status": "success", "data": {}}


def _branch() -> str:
    """Returns the branch of the working copy."""
    done = process.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
    if done["exitCode"] != 0:
        raise ApiError(msg("github_detached"))
    return done["output"].strip()


def _of_branch(client: Client, branch: str, state: str) -> Any:
    """Returns the open PR of a branch or its last one."""
    query = urlencode({"head": f"{client.repo.partition('/')[0]}:{branch}", "state": state})
    found = client.pages(f"/pulls?{query}")
    return next((pull for pull in found if pull["state"] == "open"), next(iter(found), None))


def _failure(action: str, text: str) -> ActionFailure:
    return {"status": "failure", "findings": [{"ruleId": f"git.github/{action}", "message": {"text": text}}]}


def _state(pull: Any) -> Literal["open", "closed", "merged"]:
    state: Literal["open", "closed"] = pull["state"]
    return "merged" if pull["merged_at"] else state


def _labels(pull: Any) -> list[str]:
    return [item["name"] for item in pull["labels"]]


def _merged(pull: Any, sha: str) -> ActionResult[MergeOut]:
    return {"status": "success", "data": {"sha": sha}, "events": [
        {"type": "git/change.merged", "data": {"number": pull["number"], "sha": sha, "base": pull["base"]["ref"]}}]}


def _checked(client: Client, number: int) -> Any:
    """Returns a PR once GitHub knows whether it merges."""
    for pause in (0, 1, 2, 4, 8):
        time.sleep(pause)
        pull = client.call("GET", f"/pulls/{number}")
        if pull["mergeable"] is not None or _state(pull) != "open":
            break
    return pull


# Базу, которая ушла вперед во время мержа, GitHub называет одним текстом отказа.
def _behind(pull: Any, why: str) -> bool:
    """Tells whether a fresh base in the branch can help the merge."""
    return pull["mergeable"] is False or pull["mergeable_state"] in ("dirty", "behind") or "branch was modified" in why
