"""Requests to the API of a product."""

import json
import re
import time
from collections.abc import Mapping
from contextlib import suppress
from typing import Any

from .types import ApiError, HttpResponse
from ..messages import msg

_TRANSIENT = (502, 503, 504)


# Код ответа не ошибка: что значит отказ, знает расширение. GET и HEAD при обрыве и 502-504 повторяются, запись - никогда:
# первая могла пройти. Заголовки идут только серверу из url: на другой сервер переход идет без них. Срок шага запрос не
# обрывает, поэтому его ограничивает timeout.
def request(method: str, url: str, *, headers: Mapping[str, str] | None = None, body: Any = None,
            timeout: float = 30) -> HttpResponse:
    """Sends a request, a body goes as JSON."""
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    sent = {**({} if data is None else {"Content-Type": "application/json"}), "User-Agent": "agent-harness", **(headers or {})}
    for pause in (1, 2) if method in ("GET", "HEAD") else ():
        with suppress(ApiError):
            answer = _send(method, url, sent, data, timeout)
            if answer["status"] not in _TRANSIENT:
                return answer
        time.sleep(pause)
    return _send(method, url, sent, data, timeout)


def _send(method: str, url: str, headers: Mapping[str, str], data: bytes | None, timeout: float) -> HttpResponse:
    # Импорт HTTP занимает десятую часть времени короткой команды, а нужен не каждой.
    import http.client
    import urllib.error
    import urllib.request
    from urllib.parse import urlsplit

    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: urllib.request.Request, *args: Any) -> urllib.request.Request | None:
            moved = super().redirect_request(req, *args)
            if moved and urlsplit(moved.full_url)[:2] != urlsplit(req.full_url)[:2]:
                moved.headers = {}
            return moved

    try:
        call = urllib.request.Request(url, data=data, headers=dict(headers), method=method)
        try:
            response = urllib.request.build_opener(Redirect).open(call, timeout=timeout)
        except urllib.error.HTTPError as refused:
            response = refused
        with response:
            return {"status": response.status, "body": response.read(),
                    "headers": {name.lower(): value for name, value in response.headers.items()}}
    except (OSError, ValueError, http.client.HTTPException) as error:
        server = re.sub(r"^([^:/]+://)?([^/]*@)?([^/?#]*).*", r"\3", url)
        # Отказ разбора адреса повторяет его кусками, в том числе пароль.
        cause = msg("address_invalid") if isinstance(error, (ValueError, http.client.InvalidURL)) else getattr(error, "reason", error)
        raise ApiError(msg("http_failed", method, server, cause)) from None
