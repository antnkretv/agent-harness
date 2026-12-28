"""Notes of an issue and the data the kit keeps in one of them."""

import re
from collections.abc import Iterator
from typing import Any

from modules.tracker.types import Comment, CommentOut

from ..messages import msg
from . import api, markdown
from .marks import mark, marked, visible

_BOT = re.compile(r"_bot(_[0-9a-f]+)?$")   # учетная запись токена проекта или группы
_EDIT = re.compile(r"changed (the description|title)|marked the (task|checklist item)")


def notes(key: str) -> list[dict[str, Any]]:
    """Returns all notes, those of GitLab included, from the first to the last."""
    return list(api.pages(api.path(key, "notes"), sort="asc", order_by="created_at"))


def shown(found: list[dict[str, Any]]) -> list[Comment]:
    """Returns notes of people and of the kit without its data."""
    return [{"id": str(note["id"]), "author": _author(note), "body": markdown.read(visible(note["body"])),
             "fromHuman": not _BOT.search(_author(note)) and marked(note["body"], "comment") is None}
            for note in _comments(found)]


# От имени владельца токена пишут и он сам, и комплект, поэтому его правка - неизвестно чья.
def edited_by_human(found: list[dict[str, Any]]) -> bool | None:
    """Tells whether a person made the last edit of the issue, None if it is not known."""
    edits = [_author(note) for note in found if note["system"] and _EDIT.match(note["body"])]
    if not edits:
        return None
    if _BOT.search(edits[-1]):
        return False
    return True if edits[-1] != api.login() else None


# Без маркера повтор узнает свою заметку, пока после нее никто не написал.
def publish(key: str, text: str, marker: str | None) -> CommentOut:
    """Writes a note or updates the one with the same marker."""
    body = f"{markdown.sent(text.rstrip())}\n\n{mark('comment', marker or '')}"
    found = _comments(notes(key))
    if marker:
        note = next(_own(found, "comment", marker), None)
    else:
        note = next((note for note in _own(found[-1:], "comment", "") if note["body"].strip() == body.strip()), None)
    return _put(key, note, body)


def data(key: str) -> dict[str, Any]:
    """Returns the data of the kit."""
    note = next(_own(notes(key), "data"), None)
    return dict(marked(note["body"], "data")) if note else {}


def set_data(key: str, value: dict[str, Any]) -> None:
    """Replaces the data of the kit."""
    _put(key, next(_own(notes(key), "data"), None), f"{msg('gitlab_issues_data')}\n\n{mark('data', value)}")


def _author(note: dict[str, Any]) -> str:
    return str(note["author"]["username"])


def _comments(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [note for note in found if not note["system"] and marked(note["body"], "data") is None]


# Скрытую строку может написать каждый, поэтому считаются только заметки владельца токена.
def _own(found: list[dict[str, Any]], kind: str, value: Any = None) -> Iterator[dict[str, Any]]:
    held = [note for note in found if (own := marked(note["body"], kind)) is not None and value in (None, own)]
    me = api.login() if held else ""
    return (note for note in held if _author(note) == me)


def _put(key: str, note: dict[str, Any] | None, body: str) -> CommentOut:
    if note is None:
        note = api.request("POST", api.path(key, "notes"), {"body": body})
    elif note["body"] != body:
        note = api.request("PUT", api.path(key, "notes", str(note["id"])), {"body": body})
    return {"id": str(note["id"]), "url": f"{api.server()}/{api.project()}/-/issues/{key}#note_{note['id']}"}
