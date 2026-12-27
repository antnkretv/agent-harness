"""Requests to the API of GitHub."""

import json
import re
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from core.api import config, http
from core.api.types import ApiError, HttpResponse
from modules.git.repo import origin

from ..messages import msg

_PAGE = 100
_VIEWER = "query { viewer { __typename login } }"


class Refused(ApiError):
    """Refusal of the server with its status."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


class Client:
    """Repository of the project on GitHub."""

    # Отзывы и комментарии идут от записи commentToken, а токена записи у задания ревью нет.
    def __init__(self, talk: bool = False, url: str = "") -> None:
        self.settings: Mapping[str, Any] = config.settings("git.github")
        self.url: str = (url or self.settings["url"]).rstrip("/")
        address = origin.address()
        origin.require_server(address, self.url, "repo")
        self.repo = self.settings.get("repo") or _path(address)
        tokens = [self.settings.get("token"), self.settings.get("commentToken")]
        self.token = next(filter(None, reversed(tokens) if talk else tokens), "")
        self._stands_in = talk and not tokens[1]   # говорит токен записи: своего у отзывов и комментариев нет
        public = urlsplit(self.url).hostname in ("github.com", "www.github.com")
        self._rest = "https://api.github.com" if public else f"{self.url}/api/v3"
        self._graphql = "https://api.github.com/graphql" if public else f"{self.url}/api/graphql"

    def send(self, method: str, path: str, body: Any = None) -> HttpResponse:
        """Sends a request about the repository, a refusal is an answer."""
        return self._send(method, f"{self._rest}/repos/{self.repo}{path}", body)

    def call(self, method: str, path: str, body: Any = None) -> Any:
        """Returns the answer to a request that has to succeed."""
        return self._parsed(method, path, self.send(method, path, body))

    def find(self, path: str) -> Any:
        """Returns the answer to a read, None when there is no such thing."""
        answer = self.send("GET", path)
        return None if answer["status"] == 404 else self._parsed("GET", path, answer)

    def pages(self, path: str) -> list[Any]:
        """Returns all items of a list."""
        found: list[Any] = []
        while True:
            page = len(found) // _PAGE + 1
            items = self.call("GET", f"{path}{'&' if '?' in path else '?'}{urlencode({'per_page': _PAGE, 'page': page})}")
            found += items
            if len(items) < _PAGE:
                return found

    # Прокси облачной сессии отказывает GraphQL и называет в отказе свои адреса REST.
    def graphql(self, query: str, variables: Mapping[str, Any], instead: Callable[[], Any]) -> Any:
        """Returns the data of a GraphQL query or the answer of its REST replacement in a cloud session."""
        answer = self._queried({"query": query, "variables": variables})
        if answer["status"] == 403 and b"/ccr/" in answer["body"]:
            return instead()
        found = self._parsed("POST", "graphql", answer)
        if found.get("errors"):
            raise ApiError(msg("github_refused", answer["status"], "POST", "graphql", "; ".join(item["message"] for item in found["errors"])))
        return found["data"]

    def login(self) -> str:
        """Returns the account of the token as REST names it."""
        def user() -> Any:
            found = self._parsed("GET", "user", self._send("GET", f"{self._rest}/user", None))
            return {"viewer": {"__typename": found["type"], "login": found["login"]}}

        return account(self.graphql(_VIEWER, {}, user)["viewer"])

    def _parsed(self, method: str, path: str, answer: HttpResponse) -> Any:
        try:
            return parsed(method, path or self.repo, answer)
        except Refused as refused:
            if self._stands_in and refused.status in (401, 403):
                raise Refused(refused.status, msg("github_comment_token", refused)) from None
            raise

    # Запрос GraphQL идет методом POST, который http.request не повторяет, даже если это чтение.
    def _queried(self, body: Mapping[str, Any]) -> HttpResponse:
        for pause in (1, 2) if body["query"].startswith("query") else ():
            with suppress(ApiError):
                answer = self._send("POST", self._graphql, body)
                if answer["status"] not in (502, 503, 504):
                    return answer
            time.sleep(pause)
        return self._send("POST", self._graphql, body)

    def _send(self, method: str, url: str, body: Any) -> HttpResponse:
        headers = {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {self.token}"} if self.token else {})}
        return http.request(method, url, headers=headers, body=body)


# GraphQL называет бота без окончания, с которым его знает REST.
def account(actor: Mapping[str, Any] | None) -> str:
    """Returns the REST login of a GraphQL actor, empty for a deleted one."""
    login = str((actor or {}).get("login") or "")
    return f"{login}[bot]" if (actor or {}).get("__typename") == "Bot" and not login.endswith("[bot]") else login


def segment(name: str) -> str:
    """Returns a name as one segment of an address."""
    return quote(name, safe="")


def parsed(method: str, path: str, answer: HttpResponse) -> Any:
    """Returns the body of an answer, which has to be a success."""
    status, text = answer["status"], answer["body"].decode("utf-8", "replace")
    if status < 300:
        return json.loads(text) if text.strip() else {}
    try:
        found = json.loads(text)
        problems = [item.get("message") or item.get("code") if isinstance(item, dict) else item for item in found.get("errors") or []]
        text = ": ".join(filter(None, [found.get("message"), "; ".join(map(str, problems))]))
    except (ValueError, AttributeError):
        text = text[:300]
    raise Refused(status, msg("github_refused", status, method, path, text))


def _path(address: str) -> str:
    """Returns owner/name from the address of origin."""
    found = re.search(r"([\w.-]+/[\w.-]+?)(?:\.git)?/?$", address)
    if not found:
        raise ApiError(msg("github_repo_unknown"))
    return found[1]
