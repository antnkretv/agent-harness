"""Comments of a PR and the history of its labels."""

from typing import Any

from modules.git.repo import texts
from modules.git.types import Comment, CommentOut

from .client import Client


def read(client: Client, path: str) -> list[Comment]:
    """Returns comments of a list."""
    return [{"id": str(item["id"]), "author": (item["user"] or {}).get("login", ""), "body": item["body"] or ""}
            for item in client.pages(path)]


# Вход не отличает повтор шага от такого же нового текста, поэтому сделанным считается только последний комментарий.
def post(client: Client, number: int, text: str, marker: str = "") -> CommentOut:
    """Writes a comment or rewrites the own one with the marker."""
    path = f"/issues/{number}/comments"
    known = client.pages(path)
    known = [item for item in known if marker in (item["body"] or "")] if marker else \
        [item for item in known[-1:] if (item["body"] or "").strip() == text]
    own = client.login() if known else ""
    mine = next((item for item in known if item["user"] and item["user"]["login"] == own), None)
    if mine is None:
        mine = client.call("POST", path, {"body": text})
    elif marker:
        client.call("PATCH", f"/issues/comments/{mine['id']}", {"body": text})
    return {"id": str(mine["id"]), "url": mine["html_url"]}


# Правка описания на сайте оставляет в нем перевод строки CRLF.
def description(pull: Any) -> str:
    """Returns the description of a PR."""
    return (pull["body"] or "").replace("\r\n", "\n")


def describe(client: Client, number: int, text: str, marker: str) -> CommentOut:
    """Puts a text into the description of a PR in place of the former one with the marker."""
    pull = client.call("GET", f"/pulls/{number}")
    client.call("PATCH", f"/pulls/{number}", {"body": texts.with_block(description(pull), marker, text)})
    return {"id": marker, "url": pull["html_url"]}


def labeled(client: Client, number: int, name: str) -> str:
    """Returns when a label was put on a PR last, empty if it never was."""
    return max((item["created_at"] for item in client.pages(f"/issues/{number}/events")
                if item["event"] == "labeled" and item["label"]["name"] == name), default="")
