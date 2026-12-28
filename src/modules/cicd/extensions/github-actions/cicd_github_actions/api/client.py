"""REST API of GitHub."""

import json
import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote, urlencode

from core.api import config, http
from core.api.types import ApiError, HttpResponse

from modules.cicd.repo import origin

from ..messages import msg

_PAGE = 100


class Denied(ApiError):
    """Refusal for want of a right of the token."""


# path - от репозитория, косую черту внутри имени кодирует вызывающий
def get(path: str, **query: Any) -> Any:
    """Returns what an address of the repository keeps."""
    return json.loads(answer("GET", path, **query)["body"])


# Ответ 404 у списка, которого в этом репозитории не бывает, - пустой список.
def items(path: str, key: str = "", *, optional: bool = False, **query: Any) -> Iterator[Any]:
    """Iterates over all pages of a list."""
    page = 1
    while True:
        found = send("GET", path, **query, per_page=_PAGE, page=page)
        if optional and found["status"] == 404:
            return
        data = json.loads(_accepted(found, "GET", path)["body"])
        part = data[key] if key else data
        yield from part
        if len(part) < _PAGE:
            return
        page += 1


def answer(method: str, path: str, body: Any = None, **query: Any) -> HttpResponse:
    """Sends a request that has to succeed."""
    return _accepted(send(method, path, body, **query), method, path)


def send(method: str, path: str, body: Any = None, **query: Any) -> HttpResponse:
    """Sends a request to the repository."""
    token = config.settings("cicd.github-actions").get("token")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               **({"Authorization": f"Bearer {token}"} if token else {})}
    address = f"{_api()}/repos/{repo()}" + (f"/{quote(path, safe='/%')}" if path else "") + (f"?{urlencode(query)}" if query else "")
    return http.request(method, address, headers=headers, body=body)


def repo() -> str:
    """Returns the repository as owner/name."""
    address = origin.address()
    origin.require_server(address, _url(), "repo")
    named = config.get("git.repo")
    if named:
        return str(named)
    found = re.search(r"[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", address)
    if not found:
        raise ApiError(msg("github_actions_repo_unknown"))
    return found[1]


def default_branch() -> str:
    """Returns the default branch of the repository."""
    return str(get("")["default_branch"])


def is_cloud() -> bool:
    """Tells whether the repository is at github.com."""
    return _url() == "https://github.com"


def _accepted(found: HttpResponse, method: str, path: str) -> HttpResponse:
    if found["status"] >= 300:
        try:
            cause = json.loads(found["body"])["message"]
        except (ValueError, KeyError, TypeError):
            cause = "-"
        status, address = found["status"], path or repo()
        if status == 404:
            raise ApiError(msg("github_actions_hidden", method, address, cause))
        # Предел запросов GitHub отклоняет тем же 403.
        denied = status == 403 and str(cause).startswith("Resource not accessible")
        raise (Denied if denied else ApiError)(msg("github_actions_refused", status, method, address, cause))
    return found


def _api() -> str:
    return "https://api.github.com" if is_cloud() else f"{_url()}/api/v3"


def _url() -> str:
    return str(config.get("git.url") or "https://github.com").rstrip("/")
