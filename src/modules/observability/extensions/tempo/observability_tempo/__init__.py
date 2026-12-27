"""Code of the extension observability.tempo."""

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode

from core.api import ActionResult, config, http
from core.api.types import ApiError
from modules.observability.types import QueryIn, QueryOut

_TIMEOUT = 15   # секунд на попытку: core.api.http повторяет чтение дважды
_CAUSE = 500
_TRACES = 20
_SPANS = 200
_LABELS = 300


def query(i: QueryIn) -> ActionResult[QueryOut]:
    window = {"start": _seconds(i["start"]), "end": _seconds(i["end"])}
    if i["op"] == "trace":
        result = _read(f"/api/v2/traces/{quote(i['traceId'], safe='')}", window)
        truncated = _cut_spans(result, i.get("limit", _SPANS))
    elif i["op"] == "labels":
        result = _read("/api/search/tags", window)
        truncated = _cut(result.get("tagNames", []), i.get("limit", _LABELS))
    else:
        limit = i.get("limit", _TRACES)
        result = _read("/api/search", {"q": i["expr"], "limit": limit + 1, **window})
        truncated = _cut(result.get("traces", []), limit)
    return {"status": "success", "data": {"result": result, "truncated": truncated}}


def _seconds(at: str) -> int:
    return int(datetime.fromisoformat(at).timestamp())


def _read(path: str, asked: Mapping[str, Any]) -> Any:
    """Returns the JSON answer of the API."""
    own = config.settings("observability.tempo")
    headers = {"Authorization": f"Bearer {own['token']}"} if own.get("token") else {}
    answer = http.request("GET", f"{own['url'].rstrip('/')}{path}?{urlencode(asked)}", headers=headers, timeout=_TIMEOUT)
    if answer["status"] != 200:
        raise ApiError(f"{answer['status']} {answer['body'][:_CAUSE].decode(errors='replace').strip()}")
    return json.loads(answer["body"])


# Родитель обычно начинается раньше детей: у первых по времени отрезков он чаще остается в ответе.
def _cut_spans(result: Mapping[str, Any], limit: int) -> bool:
    """Drops the latest spans over the limit, returns whether there were any."""
    blocks = result.get("trace", {}).get("resourceSpans", [])
    spans = sorted((span for block in blocks for scope in block.get("scopeSpans", []) for span in scope.get("spans", [])),
                   key=lambda span: int(span["startTimeUnixNano"]))
    if len(spans) <= limit:
        return False
    kept = {id(span) for span in spans[:limit]}
    for block in blocks:
        for scope in block.get("scopeSpans", []):
            scope["spans"] = [span for span in scope.get("spans", []) if id(span) in kept]
        block["scopeSpans"] = [scope for scope in block.get("scopeSpans", []) if scope["spans"]]
    blocks[:] = [block for block in blocks if block["scopeSpans"]]
    return True


def _cut(rows: list[Any], limit: int) -> bool:
    """Drops rows over the limit, returns whether there were any."""
    truncated = len(rows) > limit
    del rows[limit:]
    return truncated
