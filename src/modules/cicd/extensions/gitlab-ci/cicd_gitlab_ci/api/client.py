"""REST API of GitLab."""

import json
import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote, urlencode

from core.api import config, http
from core.api.types import ApiError, HttpResponse

from modules.cicd.repo import origin

from ..messages import msg

TOKEN = "GITLAB_TOKEN"

_PAGE = 100


class Denied(ApiError):
    """Refusal for want of rights, for which GitLab also answers that nothing is there."""


# path - от проекта
def get(path: str, **query: Any) -> Any:
    """Returns what an address of the project keeps."""
    return json.loads(answer("GET", path, **query)["body"])


def items(path: str, **query: Any) -> Iterator[Any]:
    """Iterates over all pages of a list."""
    page = 1
    while True:
        part = get(path, **query, per_page=_PAGE, page=page)
        yield from part
        if len(part) < _PAGE:
            return
        page += 1


def answer(method: str, path: str, body: Any = None, **query: Any) -> HttpResponse:
    """Sends a request to the project that has to succeed."""
    found = send(method, place() + (f"/{path}" if path else ""), body, **query)
    if found["status"] >= 300:
        try:
            data = json.loads(found["body"])
            cause = data.get("message") or data.get("error") or "-"
        except (ValueError, AttributeError):
            cause = "-"
        kind = Denied if found["status"] in (401, 403, 404) else ApiError
        raise kind(msg("gitlab_ci_refused", found["status"], method, path or project(), cause))
    return found


# path - от корня API
def send(method: str, path: str, body: Any = None, **query: Any) -> HttpResponse:
    """Sends a request."""
    if not token():
        raise ApiError(msg("gitlab_token_unset", TOKEN))
    return http.request(method, f"{api()}/{path}" + (f"?{urlencode(query)}" if query else ""),
                        headers={"PRIVATE-TOKEN": token()}, body=body)


def token() -> str:
    """Returns the token, empty without it."""
    return str(config.settings("cicd.gitlab-ci").get("token") or "")


def api() -> str:
    """Returns the address of the API."""
    return f"{_url()}/api/v4"


def place() -> str:
    """Returns the address of the project from the root of the API."""
    return f"projects/{quote(project(), safe='')}"


def project() -> str:
    """Returns the path of the project."""
    address = origin.address()
    origin.require_server(address, _url(), "project")
    named = config.get("git.project")
    if named:
        return str(named)
    found = re.search(r"^(?:\w+://[^/]+/|[^/:]+:)(.+?)(?:\.git)?/?$", address)
    if not found:
        raise ApiError(msg("gitlab_ci_project_unknown"))
    return found[1]


# Доверенная ветка: из нее идут все запуски строк.
def base() -> str:
    """Returns the base branch."""
    return str(config.get("base") or get("")["default_branch"])


def _url() -> str:
    return str(config.get("git.url") or "https://gitlab.com").rstrip("/")
