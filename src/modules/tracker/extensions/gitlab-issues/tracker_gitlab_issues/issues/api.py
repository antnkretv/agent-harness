"""REST of GitLab."""

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from core.api import config, http, process
from core.api.types import ApiError

from ..messages import msg

_PAGE = 100


def settings() -> Mapping[str, Any]:
    """Returns the settings of the extension and of the module."""
    return config.settings("tracker.gitlab-issues")


def server() -> str:
    """Returns the address of GitLab."""
    return str(settings()["url"]).rstrip("/")


def project() -> str:
    """Returns group/name from the setting or from origin."""
    name = settings().get("project") or ""
    if not name:
        origin = process.run(["git", "remote", "get-url", "origin"])
        name = path_on(origin["output"].strip(), server()) if origin["exitCode"] == 0 else ""
    if not re.fullmatch(r"[\w.-]+(/[\w.-]+)+", name):
        raise ApiError(msg("gitlab_issues_no_project", server()))
    return str(name)


# altssh.gitlab.com - тот же сервер. Чужой сервер - пусто: иначе запись уйдет в одноименный чужой проект.
def path_on(origin: str, address: str) -> str:
    """Returns the path of a project on a server."""
    host, path = located(origin)
    return path if f".{host}".endswith(f".{urlsplit(address).hostname}") else ""


# Адрес бывает URL и вида git@host:path.
def located(origin: str) -> tuple[str, str]:
    """Returns the host and the path of a repository address."""
    parts = urlsplit(origin if "://" in origin else "ssh://" + origin.replace(":", "/", 1))
    return parts.hostname or "", parts.path.strip("/").removesuffix(".git")


def request(method: str, path: str, body: Any = None) -> Any:
    """Sends a request and returns the JSON of the answer."""
    token = settings().get("token")
    if not token:
        raise ApiError(msg("gitlab_issues_no_token"))
    answer = http.request(method, f"{server()}/api/v4/{path}", body=body, headers={"PRIVATE-TOKEN": token})
    text = answer["body"].decode("utf-8", "replace")
    try:
        found = json.loads(text)
    except ValueError:
        found = None
    if answer["status"] >= 300 or found is None:
        reason = found.get("message") or found.get("error") if isinstance(found, dict) else text[:300]
        raise ApiError(msg("gitlab_issues_refused", answer["status"], method, path.partition("?")[0], reason))
    return found


def pages(path: str, **query: str) -> Iterator[dict[str, Any]]:
    """Returns items of all pages."""
    number = 1
    while True:
        found = request("GET", f"{path}?{urlencode({**query, 'per_page': _PAGE, 'page': number})}")
        yield from found
        if len(found) < _PAGE:
            return
        number += 1


def path(key: str = "", *parts: str) -> str:
    """Returns the path of issues or of one issue."""
    if key and not re.fullmatch(r"[0-9]+", key):
        raise ApiError(msg("gitlab_issues_bad_key", key))
    return "/".join(filter(None, ("projects", quote(project(), safe=""), "issues", key, *parts)))


def labels_path() -> str:
    """Returns the path of labels."""
    return f"projects/{quote(project(), safe='')}/labels"


def login() -> str:
    """Returns the login of the token owner."""
    return str(request("GET", "user")["username"])
