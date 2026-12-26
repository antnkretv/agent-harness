"""Comments of an issue."""

from typing import Any

from modules.tracker.types import Comment, CommentOut

from . import api

_PROPERTY = "ah"


# Скрытых строк в тексте Jira нет: чей это комментарий и его маркер хранит свойство комментария.
def shown(key: str) -> list[Comment]:
    """Returns all comments."""
    return [{"id": item["id"], "author": api.account(item.get("author")), "body": item["body"],
             "fromHuman": (item.get("author") or {}).get("accountType") != "app" and _marker(item) is None}
            for item in _items(key)]


# Без маркера повтор узнает свой комментарий, пока после него никто не написал.
def publish(key: str, text: str, marker: str | None) -> CommentOut:
    """Writes a comment or updates the one with the same marker."""
    body, items = text.strip(), _items(key)
    held = [item for item in (items if marker else items[-1:]) if _marker(item) == (marker or "")
            and (marker or item["body"].strip() == body)]
    me = api.login() if held else ""
    found = next((item for item in held if api.account(item.get("author")) == me), None)
    if found is None:
        found = api.request("POST", api.path(key, "comment"), {
            "body": body, "properties": [{"key": _PROPERTY, "value": {"marker": marker or ""}}]})
    elif found["body"].strip() != body:
        api.request("PUT", api.path(key, "comment", found["id"]), {"body": body})
    return {"id": found["id"], "url": f"{api.server()}/browse/{key}?focusedCommentId={found['id']}"}


def _marker(item: dict[str, Any]) -> str | None:
    return next((held["value"].get("marker") for held in item.get("properties") or [] if held["key"] == _PROPERTY), None)


def _items(key: str) -> list[dict[str, Any]]:
    return list(api.pages(api.path(key, "comment"), "comments", orderBy="created", expand="properties"))
