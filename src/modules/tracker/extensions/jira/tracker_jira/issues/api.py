"""REST of Jira Cloud and Jira Data Center."""

import base64
import json
import re
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import urlencode

from core.api import config, http
from core.api.types import ApiError

from ..messages import msg

_PAGE = 100


class Refused(ApiError):
    """Refusal of Jira."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


def settings() -> Mapping[str, Any]:
    """Returns the settings of the extension and of the module."""
    return config.settings("tracker.jira")


def server() -> str:
    """Returns the address of Jira."""
    return str(settings()["url"]).rstrip("/")


def cloud() -> bool:
    """Tells Jira Cloud, whose token goes with an email, from Data Center."""
    return bool(settings().get("email"))


# Версия 2: в версии 3 тексты - документы ADF, и у Data Center ее нет.
def request(method: str, path: str, body: Any = None) -> Any:
    """Sends a request and returns the JSON of the answer, None without a body."""
    given = settings()
    token, email = given.get("token"), given.get("email")
    if not token:
        raise ApiError(msg("jira_no_token"))
    access = f"Basic {base64.b64encode(f'{email}:{token}'.encode()).decode()}" if email else f"Bearer {token}"
    answer = http.request(method, f"{server()}/rest/api/2/{path}", body=body,
                          headers={"Accept": "application/json", "Authorization": access})
    text = answer["body"].decode("utf-8", "replace")
    try:
        found = json.loads(text) if text.strip() else None
    except ValueError:
        found = text[:300]
    if answer["status"] >= 300 or isinstance(found, str):
        raise Refused(answer["status"], msg("jira_refused", answer["status"], method, path.partition("?")[0], _reason(found)))
    return found


def pages(path: str, field: str, **query: str) -> Iterator[dict[str, Any]]:
    """Returns items of all pages counted by an offset."""
    start = 0
    while True:
        found = request("GET", f"{path}?{urlencode({**query, 'startAt': start, 'maxResults': _PAGE})}")
        yield from found[field]
        start += len(found[field])
        if not found[field] or start >= found["total"]:
            return


# Поиск со смещением из Jira Cloud убран.
def search(jql: str, fields: str) -> Iterator[dict[str, Any]]:
    """Returns issues of a query."""
    if not cloud():
        yield from pages("search", "issues", jql=jql, fields=fields)
        return
    query = {"jql": jql, "fields": fields, "maxResults": str(_PAGE)}
    while True:
        found = request("GET", f"search/jql?{urlencode(query)}")
        yield from found["issues"]
        if not found.get("nextPageToken"):
            return
        query["nextPageToken"] = found["nextPageToken"]


def quoted(text: str) -> str:
    """Returns a string of JQL."""
    return json.dumps(text, ensure_ascii=False)


def path(key: str, *parts: str) -> str:
    """Returns the path of an issue."""
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*-[0-9]+", key):
        raise ApiError(msg("jira_bad_key", key))
    return "/".join(("issue", key, *parts))


def account(person: Mapping[str, Any] | None) -> str:
    """Returns the id of an account in Jira Cloud and its name in Data Center."""
    return str((person or {}).get("accountId") or (person or {}).get("name") or "")


def login() -> str:
    """Returns the account of the token owner."""
    return account(request("GET", "myself"))


def _reason(found: Any) -> str:
    if not isinstance(found, dict):
        return str(found or "")
    fields = [f"{name}: {text}" for name, text in (found.get("errors") or {}).items()]
    return "; ".join([*(found.get("errorMessages") or []), *fields]) or str(found.get("message") or "")
