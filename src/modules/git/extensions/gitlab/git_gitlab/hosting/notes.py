"""Notes, threads and label history of an MR."""

import re
from datetime import datetime
from typing import Any

from modules.git.repo import texts
from modules.git.types import Comment, CommentOut, Thread

from . import markdown
from .client import Client

# GitLab не знает отзыва с вердиктом, поэтому вердикт, голову и треды замечаний несет скрытая строка заметки.
VERDICT = re.compile(r"\n*<!-- ah-review: (approve|changes) ([0-9a-f]+) ([\w,]*) ?-->\s*$")
"""Hidden line that makes a note a review."""


def read(client: Client, number: int) -> list[Any]:
    """Returns notes of people outside of the diff, the first one first."""
    found = client.pages(f"/merge_requests/{number}/notes?sort=asc&order_by=created_at")
    return [{**item, "body": markdown.read(item["body"])} for item in found if not item["system"] and not item.get("resolvable")]


def comment(note: Any) -> Comment:
    """Returns a note as a comment of the contract."""
    return {"id": str(note["id"]), "author": note["author"]["username"], "body": note["body"]}


def threads(client: Client, number: int) -> list[Thread]:
    """Returns threads that can be resolved."""
    found: list[Thread] = []
    for item in client.pages(f"/merge_requests/{number}/discussions"):
        notes = [note for note in item["notes"] if not note["system"]]
        marks = [note["resolved"] for note in notes if note["resolvable"]]
        if not marks:
            continue
        thread: Thread = {"id": item["id"], "resolved": all(marks),
                          "comments": [comment({**note, "body": markdown.read(note["body"])}) for note in notes]}
        position = notes[0].get("position") or {}
        if path := position.get("new_path") or position.get("old_path"):
            thread["path"] = path
        if line := position.get("new_line") or position.get("old_line"):
            thread["line"] = line
        found.append(thread)
    return found


# Вход не отличает повтор шага от такого же нового текста, поэтому сделанным считается только последний комментарий.
def post(client: Client, number: int, text: str, marker: str = "") -> CommentOut:
    """Writes a note or rewrites the own one with the marker."""
    path = f"/merge_requests/{number}/notes"
    known = read(client, number)
    known = [item for item in known if marker in item["body"]] if marker else \
        [item for item in known[-1:] if item["body"].strip() == markdown.stored(text)]
    own = client.user["username"] if known else ""
    mine = next((item for item in known if item["author"]["username"] == own), None)
    if mine is None:
        mine = client.call("POST", path, {"body": markdown.written(text)})
    elif marker:
        client.call("PUT", f"{path}/{mine['id']}", {"body": markdown.written(text)})
    return written(client, number, str(mine["id"]))


def describe(client: Client, number: int, text: str, marker: str) -> CommentOut:
    """Puts a text into the description of an MR in place of the former one with the marker."""
    path = f"/merge_requests/{number}"
    request = client.call("GET", path)
    body = texts.with_block(markdown.read(request["description"] or ""), marker, text)
    client.call("PUT", path, {"description": markdown.written(body)})
    return {"id": marker, "url": request["web_url"]}


def written(client: Client, number: int, id_: str) -> CommentOut:
    """Returns a note with its address."""
    return {"id": id_, "url": f"{client.url}/{client.project}/-/merge_requests/{number}#note_{id_}"}


def labeled(client: Client, number: int, name: str) -> datetime | None:
    """Returns when a label was put on an MR last, None if it never was."""
    return max((datetime.fromisoformat(item["created_at"]) for item in client.pages(f"/merge_requests/{number}/resource_label_events")
                if item["action"] == "add" and (item["label"] or {}).get("name") == name), default=None)
