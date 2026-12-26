"""Requests to the API of GitLab."""

import json
import re
from collections.abc import Mapping
from functools import cached_property
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from core.api import config, http
from core.api.types import ApiError, HttpResponse
from modules.git.repo import origin

from ..messages import msg

_PAGE = 100


class Refused(ApiError):
    """Refusal of the server with its status."""

    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


class Client:
    """Project on GitLab."""

    # Отзывы и комментарии идут от записи commentToken, а токена записи у задания ревью нет.
    def __init__(self, talk: bool = False, url: str = "") -> None:
        self.settings: Mapping[str, Any] = config.settings("git.gitlab")
        self.url: str = (url or self.settings["url"]).rstrip("/")
        address = origin.address()
        origin.require_server(address, self.url, "project")
        self.project = self.settings.get("project") or _path(address, self.url)
        tokens = [self.settings.get("token"), self.settings.get("commentToken")]
        self.token = next(filter(None, reversed(tokens) if talk else tokens), "")
        self._stands_in = talk and not tokens[1]   # говорит токен записи: своего у отзывов и комментариев нет

    def call(self, method: str, path: str, body: Any = None) -> Any:
        """Returns the answer to a request about the project, which has to succeed."""
        return self._data(method, path, self._about(method, path, body))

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
            items = self._data("GET", path, answer)
            found += items
            if not answer["headers"].get("x-next-page", len(items) == _PAGE):
                return found
            page += 1

    @cached_property
    def user(self) -> Any:
        """Returns the account of the token."""
        return self._data("GET", "/user", self._send("GET", "/user", None))

    def _data(self, method: str, path: str, answer: HttpResponse) -> Any:
        try:
            return _data(method, path or self.project, answer)
        except Refused as refused:
            if self._stands_in and refused.status in (401, 403):
                raise Refused(refused.status, msg("gitlab_comment_token", refused)) from None
            raise

    def _about(self, method: str, path: str, body: Any = None) -> HttpResponse:
        return self._send(method, f"/projects/{segment(self.project)}{path}", body)

    def _send(self, method: str, path: str, body: Any) -> HttpResponse:
        return http.request(method, f"{self.url}/api/v4{path}", headers={"PRIVATE-TOKEN": self.token} if self.token else {}, body=body)


def segment(name: str) -> str:
    """Returns a name as one segment of an address."""
    return quote(name, safe="")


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
