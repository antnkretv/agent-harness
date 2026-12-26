"""Read-only MCP server of an environment: replies to JSON-RPC messages."""

import json
from collections.abc import Mapping
from typing import Any

from core.api import call, config

from ..messages import msg
from ..stand import settings
from .tools import TOOLS

_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_PARSE_ERROR, _INVALID_REQUEST, _NO_METHOD, _INVALID_PARAMS = -32700, -32600, -32601, -32602


class _Wrong(Exception):
    """Request the server cannot execute."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code = code


class Server:
    """Server of one environment."""

    def __init__(self, name: str) -> None:
        self._stand = settings.environment(name)

    def reply(self, line: str) -> dict[str, Any] | None:
        """Returns the reply to a message, nothing for a notification."""
        number = None
        try:
            message = _message(line)
            number = message.get("id")
            if number is None or "method" not in message:
                return None
            params = message.get("params") or {}
            if not isinstance(params, dict):
                raise _Wrong(_INVALID_PARAMS, type(params).__name__)
            return {"jsonrpc": "2.0", "id": number, "result": self._result(message["method"], params)}
        except _Wrong as wrong:
            return {"jsonrpc": "2.0", "id": number, "error": {"code": wrong.code, "message": str(wrong)}}

    def _result(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            asked = params.get("protocolVersion")
            return {"protocolVersion": asked if asked in _VERSIONS else _VERSIONS[0], "capabilities": {"tools": {}},
                    "serverInfo": {"name": self._stand.get("server", self._stand["name"]), "version": "1"}}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [{"name": tool, **declared} for tool, declared in TOOLS.items()]}
        if method == "tools/call":
            tool = params.get("name")
            if not isinstance(tool, str) or tool not in TOOLS:
                raise _Wrong(_INVALID_PARAMS, msg("tool_unknown", tool))
            text, failed = self._read(tool, params.get("arguments") or {})
            return {"content": [{"type": "text", "text": text}], "isError": failed}
        raise _Wrong(_NO_METHOD, method)

    def _read(self, tool: str, args: Any) -> tuple[str, bool]:
        """Returns the text a tool reads and whether reading failed."""
        if tool == "telemetry_read":
            source = _source(args)
            if source is None:
                return msg("telemetry_none"), True
            result = call("observability.query", args, source)
        else:
            result = call("environments.exec", {"name": self._stand["name"], "tool": tool, "args": args}, self._stand["use"])
            if result["status"] == "success":
                return result["data"]["output"], result["data"]["exitCode"] != 0
        if result["status"] == "success":
            return json.dumps(result["data"], ensure_ascii=False), False
        return json.dumps(result, ensure_ascii=False), True


def _message(line: str) -> dict[str, Any]:
    try:
        found = json.loads(line)
    except ValueError as error:
        raise _Wrong(_PARSE_ERROR, str(error)) from None
    if not isinstance(found, dict):
        raise _Wrong(_INVALID_REQUEST, type(found).__name__)
    return found


def _source(args: Any) -> str | None:
    """Returns the extension that reads the kind of telemetry a query names."""
    signal = args.get("signal") if isinstance(args, dict) else None
    return next((name for name, declared in config.extensions("observability").items()
                 if signal and declared.get("capabilities", {}).get("signal") == signal), None)
