"""Comments, reviews and threads of an MR."""

import re
from datetime import datetime
from typing import Any

from core.api import ActionResult, Finding, context
from core.api.types import ApiError, Empty
from modules.git.repo import texts
from modules.git.types import (
    CommentIn, CommentOut, GetReviewIn, GetReviewOut, ReplyThreadIn, ResolveThreadIn, SubmitReviewIn, SubmitReviewOut,
)

from ..hosting import markdown, notes
from ..hosting.client import Client, Refused, segment
from ..messages import msg

_DEVELOPER = 30


def comment(i: CommentIn) -> ActionResult[CommentOut]:
    text, marker = context.render(i["template"], i["slots"]).strip(), i.get("marker", "")
    if i.get("place") == "description":
        if not marker:
            raise ApiError(msg("gitlab_marker_absent"))
        return {"status": "success", "data": notes.describe(Client(), i["number"], text, marker)}
    line = texts.hidden(marker) if marker else ""
    return {"status": "success", "data": notes.post(Client(talk=True), i["number"], texts.signed(f"{text}\n\n{line}"), line)}


# Заметка с вердиктом идет последней: по ней повтор узнает готовый отзыв.
def submit_review(i: SubmitReviewIn) -> ActionResult[SubmitReviewOut]:
    client, number, head = Client(talk=True), i["number"], i["headSha"]
    done = _last(client, number, head, i.get("after", ""))
    if not done:
        ids, rest = _remarks(client, number, head, i["findings"])
        _approve(client, number, head, i["verdict"] == "approve")
        text = markdown.written(texts.listed(i["body"], rest))
        done = client.call("POST", f"/merge_requests/{number}/notes", {
            "body": f"{text}\n\n<!-- ah-review: {i['verdict']} {head} {','.join(ids)} -->".strip()})
    return {"status": "success", "data": {"id": str(done["id"])}}


def get_review(i: GetReviewIn) -> ActionResult[GetReviewOut]:
    client, number = Client(talk=True), i["number"]
    before = notes.labeled(client, number, i["beforeLabel"]) if i.get("beforeLabel") else None
    found = _last(client, number, i["headSha"], i.get("after", ""), before)
    mark = notes.VERDICT.search(found["body"]) if found else None
    if not mark:
        return {"status": "success", "data": {"id": "", "verdict": "", "body": "", "findings": []}}
    ids = mark[3].split(",")
    remarks = [texts.finding(item["comments"][0]["body"], item.get("path", ""), item.get("line", 1), item["id"])
               for item in notes.threads(client, number) if item["id"] in ids]
    body, rest = texts.unlisted(found["body"][:mark.start()].strip())
    return {"status": "success", "data": {
        "id": str(found["id"]), "verdict": "approve" if mark[1] == "approve" else "changes",
        "body": body, "findings": [*filter(None, remarks), *rest]}}


def reply_thread(i: ReplyThreadIn) -> ActionResult[CommentOut]:
    client, number = Client(talk=True), i["number"]
    known = {item["id"]: item for item in notes.threads(client, number)}
    own = client.user["username"]
    last: CommentOut = {"id": "", "url": ""}
    for answer in i["answers"]:
        text = texts.signed(answer["body"])
        if answer["thread"] not in known:
            raise ApiError(msg("gitlab_no_thread", number, answer["thread"]))
        made = next((item["id"] for item in known[answer["thread"]]["comments"]
                     if item["author"] == own and item["body"].strip() == markdown.stored(text)), "")
        if not made:
            made = str(client.call("POST", f"/merge_requests/{number}/discussions/{answer['thread']}/notes",
                                   {"body": markdown.written(text)})["id"])
        last = notes.written(client, number, made)
    return {"status": "success", "data": last}


def resolve_thread(i: ResolveThreadIn) -> ActionResult[Empty]:
    Client().call("PUT", f"/merge_requests/{i['number']}/discussions/{segment(i['thread'])}", {"resolved": True})
    return {"status": "success", "data": {}}


# Какой записью работает CI, сессия разработчика не знает: отзыв CI узнают по скрытой строке, чужую строку - по автору.
def _last(client: Client, number: int, head: str, after: str, before: datetime | None = None) -> Any:
    """Returns the last review of the kit on a head."""
    for note in reversed(notes.read(client, number)):
        mark = notes.VERDICT.search(note["body"])
        if (mark and mark[2] == head and (not after or note["id"] > int(after))
                and (before is None or datetime.fromisoformat(note["created_at"]) <= before)
                and (client.find(f"/members/all/{note['author']['id']}") or {}).get("access_level", 0) >= _DEVELOPER):
            return note
    return None


def _remarks(client: Client, number: int, head: str, findings: list[Finding]) -> tuple[list[str], list[Finding]]:
    """Opens threads on lines of the diff and returns them with findings that have no line there."""
    if not findings:
        return [], []
    refs = client.call("GET", f"/merge_requests/{number}")["diff_refs"] or {}
    if refs.get("head_sha") != head:
        return [], findings
    changed = {item["new_path"]: item for item in client.pages(f"/merge_requests/{number}/diffs")}
    own = client.user["username"]
    # Обрыв до заметки с вердиктом оставляет открытые треды.
    known = {(item.get("path"), item.get("line"), item["comments"][0]["body"]): item["id"] for item in notes.threads(client, number)
             if not item["resolved"] and item["comments"][0]["author"] == own}
    ids, rest = [], []
    for finding in findings:
        place, text = texts.place(finding), texts.remark(finding)
        if place and (same := (*place, markdown.stored(text))) in known:
            ids.append(known[same])
            continue
        if not place or place[0] not in changed:
            rest.append(finding)
            continue
        former = _former(changed[place[0]].get("diff") or "", place[1])
        try:
            ids.append(client.call("POST", f"/merge_requests/{number}/discussions", {"body": markdown.written(text), "position": {
                "position_type": "text", **{key: refs[key] for key in ("base_sha", "start_sha", "head_sha")},
                "old_path": changed[place[0]]["old_path"], "new_path": place[0], "new_line": place[1],
                **({"old_line": former} if former else {})}})["id"])
        except Refused as refused:
            if refused.status not in (400, 422):   # строки нет в диффе
                raise
            rest.append(finding)
    return ids, rest


# Повторное одобрение GitLab отклоняет тем же кодом, что и запрет одобрять. Одобрить можно только последнюю голову,
# а отзыв на прошлую остается заметкой.
def _approve(client: Client, number: int, head: str, wanted: bool) -> None:
    """Approves an MR or takes the approval back."""
    own = client.user["username"]
    approved = own in [item["user"]["username"] for item in client.call("GET", f"/merge_requests/{number}/approvals")["approved_by"]]
    if wanted and not approved:
        try:
            client.call("POST", f"/merge_requests/{number}/approve", {"sha": head})
        except Refused as refused:
            if refused.status != 409:
                raise
    elif approved and not wanted:
        client.call("POST", f"/merge_requests/{number}/unapprove")


# Тред на строке, которую MR не менял, GitLab открывает только по обоим ее номерам.
def _former(diff: str, line: int) -> int | None:
    """Returns the number an unchanged line had before the change, None for any other line."""
    old = new = 0
    for text in diff.split("\n"):
        if start := re.match(r"@@ -(\d+)\S* \+(\d+)", text):
            old, new = int(start[1]), int(start[2])
            continue
        if text.startswith(" ") and new == line:
            return old
        old += text.startswith((" ", "-"))
        new += text.startswith((" ", "+"))
    return None
