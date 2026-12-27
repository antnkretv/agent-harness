"""Read-only MCP server of telemetry: replies to JSON-RPC messages."""

import json
from collections.abc import Mapping
from typing import Any, get_args

from core.api import ActionResult, call, config
from core.api.types import ConfigError

from ..messages import msg
from ..types import Signal

_VERSIONS = ("2025-06-18", "2024-11-05")
_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602
_INTERNAL_ERROR = -32603
_TEXT = {"type": "string"}
_TIME = {"type": "string", "format": "date-time"}
_TOOLS: dict[str, dict[str, Any]] = {
    "alerts": {
        "description": "Alerts of the project",
        "inputSchema": {
            "type": "object",
            "properties": {
                "environment": _TEXT,
                "alert": {**_TEXT, "description": "Key of one alert"},
                "matchers": {"type": "array", "items": _TEXT, "description": "Filters like name=\"value\""},
            },
        },
    },
    "query": {
        "description": "Query of metrics, logs or traces",
        "inputSchema": {
            "type": "object",
            "properties": {
                "op": {"enum": ["query", "labels", "trace"]},
                "signal": {"enum": list(get_args(Signal))},
                "start": _TIME,
                "end": _TIME,
                "limit": {"type": "integer", "minimum": 1},
                "expr": {**_TEXT, "description": "PromQL, LogQL or TraceQL of op query"},
                "traceId": {**_TEXT, "description": "Trace of op trace"},
            },
            "required": ["op", "signal", "start", "end"],
        },
    },
}


def reply(line: str) -> dict[str, Any] | None:
    """Returns the reply to a message, nothing for a notification."""
    try:
        message = json.loads(line)
    except ValueError as error:
        return {"jsonrpc": "2.0", "id": None, "error": {"code": _PARSE_ERROR, "message": str(error)}}
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": _INVALID_REQUEST, "message": type(message).__name__}}
    if "id" not in message:
        return None
    try:
        answer = _answer(message["method"], message.get("params", {}))
    except ConfigError as error:
        answer = {"error": {"code": _INTERNAL_ERROR, "message": str(error)}}
    return {"jsonrpc": "2.0", "id": message["id"], **answer}


def _answer(method: str, params: Mapping[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        asked = params["protocolVersion"]
        return {"result": {"protocolVersion": asked if asked in _VERSIONS else _VERSIONS[0], "capabilities": {"tools": {}},
                           "serverInfo": {"name": "observability", "version": "1"}}}
    if method == "ping":
        return {"result": {}}
    if method == "tools/list":
        return {"result": {"tools": [{"name": name, **_TOOLS[name]} for name in _available()]}}
    if method != "tools/call":
        return {"error": {"code": _METHOD_NOT_FOUND, "message": method}}
    if params["name"] not in _available():
        return {"error": {"code": _INVALID_PARAMS, "message": params["name"]}}
    arguments = params.get("arguments", {})
    result = _query(arguments) if params["name"] == "query" else call("observability.alerts", arguments)
    answer = result["data"] if result["status"] == "success" else result
    return {"result": {"content": [{"type": "text", "text": json.dumps(answer, ensure_ascii=False)}],
                       "isError": result["status"] != "success"}}


def _available() -> list[str]:
    """Returns the tools the enabled sources implement."""
    actions = {action for source in config.extensions("observability").values() for action in source["actions"]}
    return [name for name in _TOOLS if name in actions]


def _query(input: Mapping[str, Any]) -> ActionResult[Any]:
    """Queries the source of the requested signal."""
    limit = input.get("limit")
    if isinstance(limit, int) and limit < 1:
        return {"status": "error", "cause": msg("limit_too_small")}
    signal = input.get("signal")
    if signal not in get_args(Signal):
        # Источника для такого запроса нет: вызов без имени расширения вернет причину из сверки входа с контрактом.
        return call("observability.query", input)
    source = next((name for name, data in config.extensions("observability").items()
                   if data.get("capabilities", {}).get("signal") == signal), None)
    if source is None:
        return {"status": "error", "cause": msg("signal_no_source", signal)}
    return call("observability.query", input, source)
