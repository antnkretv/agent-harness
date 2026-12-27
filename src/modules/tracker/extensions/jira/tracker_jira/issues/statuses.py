"""Statuses of a Jira project by statuses of the contract."""

import json
from typing import Any

from modules.tracker.types import Status

from .api import settings

_CATEGORIES: dict[Status, str] = {"open": "new", "in-progress": "indeterminate", "closed": "done"}


# Статусы, которых нет в настройке, различает их категория.
def read(status: dict[str, Any]) -> Status:
    """Returns the status of the contract for a status of Jira."""
    category = status["statusCategory"]["key"]
    by_category: Status = next((known for known, key in _CATEGORIES.items() if key == category), "open")
    return _known(status["name"]) or by_category


# Без своего имени "переоткрыта" такая задача открыта.
def readable(status: Status) -> Status:
    """Returns the status an issue shows after a move to the given one."""
    name = _named().get(status)
    return (_known(name) if name else None) or ("open" if status == "reopened" else status)


def clause(status: Status) -> str:
    """Returns JQL for issues that may have a status."""
    parts = [f"status = {json.dumps(_named()[status], ensure_ascii=False)}"] if status in _named() else []
    parts += [f'statusCategory = "{_CATEGORIES[status]}"'] if status in _CATEGORIES else []
    return f"({' OR '.join(parts)})"


# Не у каждого процесса закрытая задача возвращается в начало, поэтому переоткрывает и переход в работу.
def transition(found: list[dict[str, Any]], status: Status) -> str | None:
    """Returns the id of the transition to a status."""
    name = _named().get(status)
    if name is not None:
        return next((item["id"] for item in found if item["to"]["name"].lower() == str(name).lower()), None)
    wanted = ["new", "indeterminate"] if status == "reopened" else [_CATEGORIES[status]]
    return next((item["id"] for category in wanted for item in found if item["to"]["statusCategory"]["key"] == category), None)


def named(status: Status) -> str:
    """Returns the name of a status for people."""
    return str(_named().get(status, status))


# Одно имя бывает у двух статусов, например у "открыта" и "переоткрыта": читается первый.
def _known(name: str) -> Status | None:
    return next((status for status in (*_CATEGORIES, "reopened") if str(_named().get(status, "")).lower() == name.lower()), None)


def _named() -> dict[Status, Any]:
    return dict(settings().get("statuses") or {})
