"""REST and GraphQL of GitHub."""

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import urlencode, urlsplit

from core.api import config, http, process
from core.api.types import ApiError

from ..messages import msg

_PAGE = 100


class Refused(ApiError):
    """Refusal of GitHub."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


def settings() -> Mapping[str, Any]:
    """Returns the settings of the extension and of the module."""
    return config.settings("tracker.github-issues")


def server() -> str:
    """Returns the address of GitHub."""
    return str(settings()["url"]).rstrip("/")


def repo() -> str:
    """Returns owner/name from the setting or from origin."""
    name = settings().get("repo") or ""
    if not name:
        origin = process.run(["git", "remote", "get-url", "origin"])
        name = path_on(origin["output"].strip(), server()) if origin["exitCode"] == 0 else ""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", name):
        raise ApiError(msg("github_issues_no_repo", server()))
    return str(name)


# Адрес бывает URL и вида git@host:path. ssh.github.com - тот же сервер. Чужой сервер - пусто: иначе запись уйдет в
# одноименный чужой репозиторий.
def path_on(origin: str, address: str) -> str:
    """Returns the path of a repository on a server."""
    parts = urlsplit(origin if "://" in origin else "ssh://" + origin.replace(":", "/", 1))
    same = f".{parts.hostname}".endswith(f".{urlsplit(address).hostname}")
    return parts.path.strip("/").removesuffix(".git") if same else ""


def request(method: str, path: str, body: Any = None) -> Any:
    """Sends a request and returns the JSON of the answer."""
    token = settings().get("token")
    if not token:
        raise ApiError(msg("github_issues_no_token"))
    answer = http.request(method, f"{_base()}/{path}" if path != "graphql" else _graphql(), body=body,
                          headers={"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}"})
    text = answer["body"].decode("utf-8", "replace")
    try:
        found = json.loads(text)
    except ValueError:
        found = None
    if answer["status"] >= 300 or found is None:
        reason = found.get("message") if isinstance(found, dict) else text[:300]
        raise Refused(answer["status"], msg("github_issues_refused", answer["status"], method, path.partition("?")[0], reason))
    return found


def pages(path: str, **query: str) -> Iterator[dict[str, Any]]:
    """Returns items of all pages."""
    number = 1
    while True:
        found = request("GET", f"{path}?{urlencode({**query, 'per_page': _PAGE, 'page': number})}")
        if isinstance(found, dict):
            if found["incomplete_results"]:
                raise ApiError(msg("github_issues_search_partial"))
            found = found["items"]
        yield from found
        if len(found) < _PAGE:
            return
        number += 1


def path(key: str = "", *parts: str) -> str:
    """Returns the path of issues or of one issue."""
    if key and not re.fullmatch(r"[0-9]+", key):
        raise ApiError(msg("github_issues_not_issue", key, repo()))
    return "/".join(filter(None, ("repos", repo(), "issues", key, *parts)))


def labels_path() -> str:
    """Returns the path of labels."""
    return f"repos/{repo()}/labels"


# Токену приложения, например токену GitHub Actions, GET /user отказывает с 403, а GraphQL не добавляет к имени [bot].
def login() -> str:
    """Returns the login of the token owner."""
    try:
        return str(request("GET", "user")["login"])
    except Refused as refused:
        if refused.status != 403:
            raise
    viewer = graphql("query { viewer { __typename login } }", {})["viewer"]
    name = str(viewer["login"])
    return f"{name}[bot]" if viewer["__typename"] == "Bot" and not name.endswith("[bot]") else name


def graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    """Returns the data of a GraphQL query."""
    answer = request("POST", "graphql", {"query": query, "variables": variables})
    if answer.get("errors"):
        raise ApiError(msg("github_issues_refused", 200, "POST", "graphql", answer["errors"][0].get("message")))
    return dict(answer["data"])


def _base() -> str:
    return "https://api.github.com" if _public() else f"{server()}/api/v3"


def _graphql() -> str:
    return "https://api.github.com/graphql" if _public() else f"{server()}/api/graphql"


def _public() -> bool:
    return urlsplit(server()).hostname in ("github.com", "www.github.com")
