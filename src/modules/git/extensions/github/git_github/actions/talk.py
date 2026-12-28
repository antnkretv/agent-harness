"""Comments, reviews and threads of a PR."""

import re
from typing import Any

from core.api import ActionResult, context
from core.api.types import ApiError, Empty
from modules.git.repo import texts
from modules.git.types import (
    CommentIn, CommentOut, GetReviewIn, GetReviewOut, ReplyThreadIn, ResolveThreadIn, SubmitReviewIn, SubmitReviewOut, Verdict,
)

from ..hosting import comments, threads
from ..hosting.client import Client, Refused
from ..messages import msg

_MARK = "<!-- ah-review -->"
_EVENTS = {"approve": "APPROVE", "changes": "REQUEST_CHANGES"}
_VERDICTS: dict[str, Verdict] = {"APPROVED": "approve", "CHANGES_REQUESTED": "changes"}
_MEMBERS = ("OWNER", "MEMBER", "COLLABORATOR")


def comment(i: CommentIn) -> ActionResult[CommentOut]:
    text, marker = context.render(i["template"], i["slots"]).strip(), i.get("marker", "")
    if i.get("place") == "description":
        if not marker:
            raise ApiError(msg("github_marker_absent"))
        return {"status": "success", "data": comments.describe(Client(), i["number"], text, marker)}
    line = texts.hidden(marker) if marker else ""
    return {"status": "success", "data": comments.post(Client(), i["number"], texts.signed(f"{text}\n\n{line}"), line)}


def submit_review(i: SubmitReviewIn) -> ActionResult[SubmitReviewOut]:
    client, number = Client(), i["number"]
    done = _last(client, number, i["headSha"], i.get("after", ""))
    if not done:
        shown = _shown(client, number, i["headSha"]) if i["findings"] else {}
        inline, rest = [], []
        for finding in i["findings"]:
            place = texts.place(finding)
            if place and any(place[1] in lines for lines in shown.get(place[0], [])):
                inline.append({"path": place[0], "line": place[1], "side": "RIGHT", "body": texts.remark(finding)})
            else:
                rest.append(finding)
        body = {
            "commit_id": i["headSha"], "event": _EVENTS[i["verdict"]], "comments": inline,
            "body": f"{texts.listed(i['body'], rest)}\n\n{_MARK}".strip()}
        try:
            done = client.call("POST", f"/pulls/{number}/reviews", body)
        except Refused as refused:
            if "not permitted to approve" not in str(refused):
                raise
            raise ApiError(msg("github_approval_closed", refused)) from None
    return {"status": "success", "data": {"id": str(done["id"])}}


def get_review(i: GetReviewIn) -> ActionResult[GetReviewOut]:
    client, number = Client(), i["number"]
    before = comments.labeled(client, number, i["beforeLabel"]) if i.get("beforeLabel") else ""
    found = _last(client, number, i["headSha"], i.get("after", ""), before)
    if not found:
        return {"status": "success", "data": {"id": "", "verdict": "", "body": "", "findings": []}}
    known = {item["comments"][0]["id"]: item["id"] for item in threads.threads(client, number)}
    remarks = [texts.finding(item["body"], item["path"], item.get("line") or item.get("original_line") or 1, known.get(str(item["id"])))
               for item in client.pages(f"/pulls/{number}/comments") if item["pull_request_review_id"] == found["id"]]
    body, rest = texts.unlisted(found["body"].rpartition(_MARK)[0].strip())
    return {"status": "success", "data": texts.review(str(found["id"]), _VERDICTS[found["state"]], body, [*filter(None, remarks), *rest])}


def reply_thread(i: ReplyThreadIn) -> ActionResult[CommentOut]:
    client, number = Client(), i["number"]
    known = {item["id"]: item for item in threads.threads(client, number)}
    own = client.login()
    last: CommentOut = {"id": "", "url": ""}
    for answer in i["answers"]:
        text = texts.signed(answer["body"])
        if answer["thread"] not in known:
            raise ApiError(msg("github_no_thread", number, answer["thread"]))
        said = known[answer["thread"]]["comments"]
        made = next((item["id"] for item in said if item["author"] == own and item["body"].strip() == text), "")
        if not made:
            made = str(client.call("POST", f"/pulls/{number}/comments/{said[0]['id']}/replies", {"body": text})["id"])
        last = {"id": made, "url": f"{client.url}/{client.repo}/pull/{number}#discussion_r{made}"}
    return {"status": "success", "data": last}


def resolve_thread(i: ResolveThreadIn) -> ActionResult[Empty]:
    threads.resolve(Client(), i["number"], i["thread"])
    return {"status": "success", "data": {}}


# Какой записью работает CI, сессия разработчика не знает: отзыв CI узнают по пометке комплекта, чужую пометку - по автору.
def _last(client: Client, number: int, head: str, after: str, before: str = "") -> Any:
    """Returns the last review of the kit on a head."""
    found = [item for item in client.pages(f"/pulls/{number}/reviews")
             if item["state"] in _VERDICTS and item["commit_id"] == head and _MARK in (item["body"] or "")
             and item["user"] and (item["user"]["type"] == "Bot" or item["author_association"] in _MEMBERS)
             and (not after or item["id"] > int(after)) and (not before or item["submitted_at"] <= before)]
    return found[-1] if found else None


# Замечание вне диффа GitHub отклоняет вместе со всем отзывом.
def _shown(client: Client, number: int, head: str) -> dict[str, list[range]]:
    """Returns lines of files a review can comment on, nothing for a head that is not the last one."""
    if client.call("GET", f"/pulls/{number}")["head"]["sha"] != head:
        return {}
    return {item["filename"]: [range(int(start), int(start) + int(size or 1)) for start, size in
                               re.findall(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", item.get("patch") or "", re.MULTILINE)]
            for item in client.pages(f"/pulls/{number}/files")}
