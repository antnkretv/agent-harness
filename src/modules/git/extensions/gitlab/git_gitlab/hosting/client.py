"""Requests to the API of GitLab."""

import json
import re
from collections.abc import Mapping
from functools import cached_property
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from core.api import config, http, process
from core.api.types import ApiError, HttpResponse

from ..messages import msg

_PAGE = 100


class Refused(ApiError):
    """Refusal of the server with its status."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


class Client:
    """Project on GitLab."""

    # Отзывы и комментарии идут от записи commentToken, а у задания ревью другого токена нет.
    def __init__(self, talk: bool = False, url: str = "") -> None:
        self.settings: Mapping[str, Any] = config.settings("git.gitlab")
        self.url: str = (url or self.settings["url"]).rstrip("/")
        address = _address()
        there = server_of(address, self.url)
        # Сервер и проект, которые назвал человек, сильнее origin: в нем бывает имя хоста из настроек ssh.
        named = self.settings.get("project") and config.source("git.url")["source"] != "default"
        if there not in ("", self.url) and not named:
            raise ApiError(msg("gitlab_other_server", there, self.url))
        self.project = self.settings.get("project") or _path(address, self.url)
        tokens = [self.settings.get("token"), self.settings.get("commentToken")]
        self.token = next(filter(None, reversed(tokens) if talk else tokens), "")

    def call(self, method: str, path: str, body: Any = None) -> Any:
        """Returns the answer to a request about the project, which has to succeed."""
        return _data(method, path, self._about(method, path, body))

    def find(self, path: str) -> Any:
        """Returns the answer to a read, None when there is no such thing."""
        try:
            return self.call("GET", path)
        except Refused as refused:
            if refused.status != 404:
                raise
            return None

    # Скрытые от учетной записи заметки GitLab убирает уже со страницы: неполная бывает не последней.
    def pages(self, path: str) -> list[Any]:
        """Returns all items of a list."""
        found: list[Any] = []
        page = 1
        while True:
            answer = self._about("GET", f"{path}{'&' if '?' in path else '?'}{urlencode({'per_page': _PAGE, 'page': page})}")
            items = _data("GET", path, answer)
            found += items
            if not answer["headers"].get("x-next-page", len(items) == _PAGE):
                return found
            page += 1

    @cached_property
    def user(self) -> Any:
        """Returns the account of the token."""
        return _data("GET", "/user", self._send("GET", "/user", None))

    def _about(self, method: str, path: str, body: Any = None) -> HttpResponse:
        return self._send(method, f"/projects/{segment(self.project)}{path}", body)

    def _send(self, method: str, path: str, body: Any) -> HttpResponse:
        return http.request(method, f"{self.url}/api/v4{path}", headers={"PRIVATE-TOKEN": self.token} if self.token else {}, body=body)


def segment(name: str) -> str:
    """Returns a name as one segment of an address."""
    return quote(name, safe="")


# altssh.gitlab.com - тот же сервер. Адрес origin бывает URL и вида git@host:path, у пути в файловой системе сервера нет.
def server_of(address: str, url: str) -> str:
    """Returns the server of a repository address: url or the one it differs from, empty without a server."""
    parts = urlsplit(address if "://" in address else f"ssh://{address.replace(':', '/', 1)}" if ":" in address else "")
    if not parts.hostname or f".{parts.hostname}".endswith(f".{urlsplit(url).hostname}"):
        return url if parts.hostname else ""
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}" if parts.scheme.startswith("http") else f"https://{parts.hostname}"


def _address() -> str:
    """Returns the address of origin, empty without it."""
    done = process.run(["git", "remote", "get-url", "origin"])
    return done["output"].strip() if done["exitCode"] == 0 else ""


# GitLab бывает установлен в подкаталоге адреса, в адресе SSH его нет.
def _path(address: str, url: str) -> str:
    """Returns group/name from the address of origin."""
    path = urlsplit(address).path if "://" in address else address.partition(":")[2]
    folder = f"{urlsplit(url).path.strip('/')}/" if address.startswith("http") else ""
    path = path.strip("/").removeprefix(folder).removesuffix(".git")
    if not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)+", path):
        raise ApiError(msg("gitlab_project_unknown"))
    return path


def _data(method: str, path: str, answer: HttpResponse) -> Any:
    status, text = answer["status"], answer["body"].decode("utf-8", "replace")
    if status < 300:
        return json.loads(text) if text.strip() else {}
    try:
        found = json.loads(text)
        why = found.get("message") or found.get("error")
        text = why if isinstance(why, str) else json.dumps(why, ensure_ascii=False)
    except (ValueError, AttributeError):
        text = text[:300]
    raise Refused(status, msg("gitlab_refused", status, method, path, text))
