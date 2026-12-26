"""What the rows need at the server: a webhook, schedules and protected branches."""

import json
import re
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import quote

from core.api import config, process
from core.api.types import ApiError

from ..files import project, runs
from ..messages import msg
from . import client

_NAME = "agent-harness"
_WHOLE_TOKEN = 20
_EVENTS = {"merge_requests_events": True, "note_events": True, "issues_events": True, "push_events": False, "enable_ssl_verification": True}


# Повтор ничего не дублирует: каждая часть сначала ищет готовое. Отказ одной не мешает остальным.
def ensure() -> list[str]:
    """Makes what the rows lack, takes away what no row needs and returns what is left to do."""
    refused = []
    parts: tuple[Callable[[], None], ...] = (_hook, _schedules, _branches)
    for part in parts:
        try:
            part()
        except ApiError as error:
            refused.append(str(error))
    try:
        refused += clean(spare())
    except ApiError as error:
        refused.append(str(error))
    return list(dict.fromkeys(refused))


# Кончается на первом отказе: без токена триггера оставшийся вебхук уже не узнать.
def clean(found: list[tuple[str, str]]) -> list[str]:
    """Removes what no row needs and returns what is left."""
    foreign = [msg("gitlab_left", name) for name, path in found if not path]
    try:
        for _, path in found:
            if path:
                client.answer("DELETE", path)
    except ApiError as error:
        return [*foreign, str(error)]
    return foreign


def hooked() -> bool:
    """Tells whether the events the rows need start pipelines."""
    if not _listens():
        return True
    target = _target()
    return any(item["url"].startswith(target) and all(item.get(name) == value for name, value in _EVENTS.items()) for item in client.items("hooks"))


def spare() -> list[tuple[str, str]]:
    """Returns what no row needs with its address, empty for what only its owner can remove."""
    if not on_base():
        return []
    found = []
    if not _listens():
        known = _triggers()
        found += [("webhook", f"hooks/{item['id']}") for item in _hooks(known)] + [("trigger token", f"triggers/{item['id']}") for item in known]
        found += [(f"webhook of {item['owner']['username']}", "") for item in client.items("triggers") if item.get("description") == _NAME and item not in known]
    kept = {schedule_name(line) for line, row in runs.triggers().items() if row["on"] == "schedule"}
    found += [(item["description"], f"pipeline_schedules/{item['id']}") for item in client.items("pipeline_schedules")
              if item["description"].startswith("ah-") and item["description"] not in kept
              and _named(client.get(f"pipeline_schedules/{item['id']}"))]   # расписание без AH_ROW завел проект
    return found


# Вебхук и расписания одни на команду: отставшая копия и чужая ветка не знают, какие строки у нее есть.
def on_base() -> bool:
    """Tells whether the rows are those of the base branch at the server."""
    clone = str(project.main_clone())
    head = process.run(["git", "rev-parse", "HEAD"], cwd=clone)["output"].strip()
    edited = process.run(["git", "status", "--porcelain", "--", ".ah/config.yaml"], cwd=clone)["output"].strip()
    return not edited and client.get(f"repository/branches/{quote(client.base(), safe='')}")["commit"]["id"] == head


def unprotected() -> list[str]:
    """Returns masks of release branches no protection covers."""
    present = [item["name"] for item in client.items("protected_branches")]
    masks = [re.sub(r"\$\{\w+\}", "*", config.get(f"git.{name}")) for name in ("release-branch", "hotfix-branch")]
    return [mask for mask in masks if not any(_covers(name, mask) for name in present)]


def unscheduled() -> Iterator[tuple[str, str]]:
    """Returns schedule rows without an active schedule, with their cron."""
    for line, cron, found in _planned():
        if found is None or not _fits(found, cron) or not _named(found):
            yield line, cron


def schedule_name(line: str) -> str:
    """Returns the description of the schedule of a row."""
    return f"ah-{line}"


# Адрес вебхука хранит токен триггера, поэтому в сообщениях адреса нет. Чужой вебхук на тот же адрес не правится: свой
# узнается по токену триггера комплекта.
def _hook() -> None:
    if hooked():
        return
    known = _triggers()
    trigger = known[0] if known else json.loads(client.answer("POST", "triggers", {"description": _NAME})["body"])
    body = {"url": f"{_target()}{trigger['token']}", **_EVENTS}
    if own := _hooks([trigger]):
        client.answer("PUT", f"hooks/{own[0]['id']}", body)
    else:
        client.answer("POST", "hooks", body)


def _schedules() -> None:
    for line, cron, found in _planned():
        wanted = {"cron": cron, "ref": client.base(), "active": True}
        if found is None:
            found = json.loads(client.answer("POST", "pipeline_schedules", {"description": schedule_name(line), **wanted})["body"])
        elif not _fits(found, cron):
            client.answer("PUT", f"pipeline_schedules/{found['id']}", wanted)
        if not _named(found):
            client.answer("POST", f"pipeline_schedules/{found['id']}/variables", {"key": "AH_ROW", "value": line})


def _branches() -> None:
    for mask in unprotected():
        client.answer("POST", "protected_branches", {"name": mask, "push_access_level": 40, "merge_access_level": 30})


def _listens() -> bool:
    return any(row["on"] in ("label", "mention") for row in runs.triggers().values())


def _target() -> str:
    """Returns the address of the webhook without the token."""
    return f"{client.api()}/projects/{client.get('')['id']}/ref/{quote(client.base(), safe='')}/trigger/pipeline?token="


# Чужой токен GitLab отдает обрезанным, и вебхук по нему не узнать.
def _triggers() -> list[Any]:
    """Returns trigger tokens of the kit this user has made."""
    return [item for item in client.items("triggers") if item.get("description") == _NAME and len(item.get("token") or "") >= _WHOLE_TOKEN]


def _hooks(triggers: list[Any]) -> list[Any]:
    """Returns webhooks that use trigger tokens."""
    ends = tuple(f"/trigger/pipeline?token={item['token']}" for item in triggers)
    return [item for item in client.items("hooks") if item["url"].endswith(ends)] if ends else []


def _named(found: Any) -> bool:
    return any(item["key"] == "AH_ROW" for item in found.get("variables") or [])


def _covers(present: str, mask: str) -> bool:
    return present == mask or present.endswith("*") and "*" not in present[:-1] and mask.startswith(present[:-1])


# Переменные есть только у одного расписания, а не в списке. Без строк сервер не спрашивается.
def _planned() -> Iterator[tuple[str, str, Any]]:
    """Returns schedule rows with their cron and their schedule at the server."""
    rows = {line: runs.cron(row) for line, row in runs.triggers().items() if row["on"] == "schedule"}
    present = list(client.items("pipeline_schedules")) if rows else []
    for line, cron in rows.items():
        found = next((item for item in present if item.get("description") == schedule_name(line)), None)
        yield line, cron, client.get(f"pipeline_schedules/{found['id']}") if found else None


def _fits(found: Any, cron: str) -> bool:
    return bool(found["active"]) and found["cron"] == cron and found["ref"].removeprefix("refs/heads/") == client.base()
