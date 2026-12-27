"""Comments of an issue and the data the kit keeps in one of them."""

from collections.abc import Iterator
from typing import Any

from modules.tracker.types import Comment, CommentOut

from ..messages import msg
from . import api
from .marks import mark, marked, visible


def shown(key: str) -> list[Comment]:
    """Returns comments without the data of the kit."""
    return [{"id": str(item["id"]), "author": _author(item), "body": visible(item["body"]),
             "fromHuman": item["user"]["type"] != "Bot" and marked(item["body"], "comment") is None}
            for item in _items(key) if marked(item["body"], "data") is None]


# Без маркера повтор узнает свой комментарий, пока после него никто не написал.
def publish(key: str, text: str, marker: str | None) -> CommentOut:
    """Writes a comment or updates the one with the same marker."""
    body = f"{text.rstrip()}\n\n{mark('comment', marker or '')}"
    items = [item for item in _items(key) if marked(item["body"], "data") is None]
    if marker:
        found = next(_own(items, "comment", marker), None)
    else:
        found = next((item for item in _own(items[-1:], "comment", "") if item["body"].strip() == body.strip()), None)
    return _put(key, found, body)


def data(key: str) -> dict[str, Any]:
    """Returns the data of the kit."""
    found = next(_own(list(_items(key)), "data"), None)
    return dict(marked(found["body"], "data")) if found else {}


def set_data(key: str, value: dict[str, Any]) -> None:
    """Replaces the data of the kit."""
    found = next(_own(list(_items(key)), "data"), None)
    _put(key, found, f"{msg('github_issues_data')}\n\n{mark('data', value)}")


def _author(item: dict[str, Any]) -> str:
    return str(item["user"]["login"])


def _items(key: str) -> Iterator[dict[str, Any]]:
    # У комментария удаленной учетной записи автора нет.
    for item in api.pages(api.path(key, "comments")):
        yield {**item, "body": item["body"] or "", "user": item["user"] or {"login": "ghost", "type": "User"}}


# Скрытую строку может написать каждый, поэтому считаются только комментарии владельца токена.
def _own(items: list[dict[str, Any]], kind: str, value: Any = None) -> Iterator[dict[str, Any]]:
    found = [item for item in items if (held := marked(item["body"], kind)) is not None and value in (None, held)]
    me = api.login() if found else ""
    return (item for item in found if _author(item) == me)


def _put(key: str, found: dict[str, Any] | None, body: str) -> CommentOut:
    if found is None:
        found = api.request("POST", api.path(key, "comments"), {"body": body})
    elif found["body"] != body:
        found = api.request("PATCH", api.path("", "comments", str(found["id"])), {"body": body})
    return {"id": str(found["id"]), "url": found["html_url"]}
