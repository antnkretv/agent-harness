"""Code of the extension observability.prometheus."""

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
_SERIES = 30
_LABELS = 300
_POINTS = 60    # точек на ряд
_MIN_STEP = 60  # секунд
msg = messages.reader(Path(__file__).parent)


def query(i: QueryIn) -> ActionResult[QueryOut]:
    window = {"start": i["start"], "end": i["end"]}
    if i["op"] == "trace":
        return {"status": "error", "cause": msg("prometheus_no_traces")}
    if i["op"] == "labels":
        result = _read("/api/v1/labels", window)
        rows, limit = result["data"], i.get("limit", _LABELS)
    else:
        result = _read("/api/v1/query_range", {"query": i["expr"], "step": _step(i["start"], i["end"]), **window})
        rows, limit = result["data"]["result"], i.get("limit", _SERIES)
    truncated = len(rows) > limit
    del rows[limit:]
    return {"status": "success", "data": {"result": result, "truncated": truncated}}


def _read(path: str, asked: Mapping[str, Any]) -> Any:
    """Returns the JSON answer of the API."""
    own = config.settings("observability.prometheus")
    headers = {"Authorization": f"Bearer {own['token']}"} if own.get("token") else {}
    answer = http.request("GET", f"{own['url'].rstrip('/')}{path}?{urlencode(asked)}", headers=headers, timeout=_TIMEOUT)
    if answer["status"] != 200:
        raise ApiError(f"{answer['status']} {answer['body'][:_CAUSE].decode(errors='replace').strip()}")
    return json.loads(answer["body"])


def _step(start: str, end: str) -> int:
    window = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    return max(_MIN_STEP, math.ceil(window.total_seconds() / _POINTS))
