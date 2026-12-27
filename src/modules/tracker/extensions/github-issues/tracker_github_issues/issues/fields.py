"""Title, labels and status of an issue."""

import re
from collections.abc import Iterable
from typing import Any, Literal

from modules.tracker.types import Status, TitleVars

from .api import labels_path, pages, settings

KIT = "ah"
"""Label of issues the kit finds by a key."""

IN_PROGRESS = "in-progress"
"""Label of issues in work."""

_NAMES = ("type", "priority", "area")
_VARIABLE = re.compile(r"[(\[{]*(\$\{(\w+)\})[)\]}]*:?[ _/-]?")
_FIELD = re.compile(r"(type|priority|area) *(?:::|[:/]) *(.+)", re.IGNORECASE)
_TYPES = {"bug": "Bug", "enhancement": "Feature", "feature": "Feature"}


# Пустая переменная уходит вместе со скобками, двоеточием и разделителем.
def title(values: TitleVars) -> str:
    """Returns the title by the template of the module."""
    template, known = str(settings()["title"]), {name: str(value) for name, value in values.items() if value}
    text = _VARIABLE.sub(lambda found: found[0].replace(found[1], known[found[2]]) if found[2] in known else "", template).strip()
    # Разделитель перед последней переменной лежит в куске предыдущей.
    names = [name for _, name in _VARIABLE.findall(template)]
    return text.rstrip(" -_/") if names and names[-1] not in known else text


def of_title(values: TitleVars) -> list[str]:
    """Returns labels for the type, the priority and the area."""
    given: dict[str, Any] = {**values}
    found = {name: f"{name}:{given[name.title()]}" for name in _NAMES if given.get(name.title())}
    if "type" in found:
        found["type"] = _usual(given["Type"]) or found["type"]
    return list(found.values())


def replaced(labels: list[str], values: TitleVars) -> list[str]:
    """Returns labels of an issue that give way to the ones of a new title."""
    names = {name.lower() for name, value in values.items() if value}
    return [label for label in labels if _parsed(label)[0] in names]


def field(labels: Iterable[str], name: Literal["type", "priority", "area"]) -> str | None:
    """Returns the type, the priority or the area the labels name."""
    return next((value for known, value in map(_parsed, labels) if known == name), None)


def names(item: dict[str, Any]) -> list[str]:
    """Returns the labels of an issue."""
    return [label["name"] for label in item["labels"]]


# Регистр меток GitHub не различает: задача получает метку в том виде, в каком ее завел проект.
def status(item: dict[str, Any]) -> Status:
    """Returns the status of an issue."""
    if item["state"] == "closed":
        return "closed"
    return "in-progress" if IN_PROGRESS in map(str.lower, names(item)) else "open"


def with_status(labels: list[str], wanted: Status) -> list[str]:
    """Returns labels of an issue in a status."""
    return [*(label for label in labels if label.lower() != IN_PROGRESS), *([IN_PROGRESS] if wanted == "in-progress" else [])]


# Метка bug или enhancement в проекте уже есть - вторую о том же расширение не заводит.
def _usual(value: str) -> str | None:
    """Returns the label of the project that people use for a type."""
    usual = [label for label, name in _TYPES.items() if name.lower() == value.lower()]
    known = {label["name"].lower(): str(label["name"]) for label in pages(labels_path())} if usual else {}
    return next((known[label] for label in usual if label in known), None)


def _parsed(label: str) -> tuple[str, str]:
    """Returns what a label names and its value, empty for other labels."""
    found = _FIELD.fullmatch(label)
    if not found:
        return ("type", _TYPES[label.lower()]) if label.lower() in _TYPES else ("", "")
    name, value = found[1].lower(), found[2]
    return name, _TYPES.get(value.lower(), value) if name == "type" else value
