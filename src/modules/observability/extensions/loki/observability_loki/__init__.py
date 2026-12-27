"""Code of the extension observability.loki."""

import json
import math
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from core.api import ActionResult, config, http, messages
from core.api.types import ApiError
from modules.observability.types import QueryIn, QueryOut

_TIMEOUT = 15   # секунд на попытку: core.api.http повторяет чтение дважды
_CAUSE = 500
_ROWS = 100
_LABELS = 300
_POINTS = 60    # точек на ряд метрического запроса
_MIN_STEP = 60  # секунд
msg = messages.reader(Path(__file__).parent)


def query(i: QueryIn) -> ActionResult[QueryOut]:
    window = {"start": i["start"], "end": i["end"]}
    if i["op"] == "trace":
        return {"status": "error", "cause": msg("loki_no_traces")}
    if i["op"] == "labels":
        result = _read("/loki/api/v1/labels", window)
        truncated = _cut(result.get("data", []), i.get("limit", _LABELS))
    else:
        limit = i.get("limit", _ROWS)
        result = _read("/loki/api/v1/query_range",
                       {"query": i["expr"], "limit": limit + 1, "direction": "backward",
                        "step": _step(i["start"], i["end"]), **window})
        data = result["data"]
        truncated = (_cut_lines if data["resultType"] == "streams" else _cut)(data["result"], limit)
    return {"status": "success", "data": {"result": result, "truncated": truncated}}


def _read(path: str, asked: Mapping[str, Any]) -> Any:
    """Returns the JSON answer of the API."""
    own = config.settings("observability.loki")
    headers = {"Authorization": f"Bearer {own['token']}"} if own.get("token") else {}
    answer = http.request("GET", f"{own['url'].rstrip('/')}{path}?{urlencode(asked)}", headers=headers, timeout=_TIMEOUT)
    if answer["status"] != 200:
        raise ApiError(f"{answer['status']} {answer['body'][:_CAUSE].decode(errors='replace').strip()}")
    return json.loads(answer["body"])


def _cut(rows: list[Any], limit: int) -> bool:
    """Drops rows over the limit, returns whether there were any."""
    truncated = len(rows) > limit
    del rows[limit:]
    return truncated


def _step(start: str, end: str) -> int:
    window = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    return max(_MIN_STEP, math.ceil(window.total_seconds() / _POINTS))


# Запрошена одна строка сверх предела: в потоке строки идут от новых к старым, лишняя - самая старая из последних.
def _cut_lines(streams: list[Any], limit: int) -> bool:
    """Drops the line over the limit, returns whether there was one."""
    truncated = sum(len(stream["values"]) for stream in streams) > limit
    if truncated:
        oldest = min(streams, key=lambda stream: int(stream["values"][-1][0]))
        oldest["values"].pop()
        if not oldest["values"]:
            streams.remove(oldest)
    return truncated
