"""Proxy of an MCP server over stdio."""

import contextvars
import json
import os
import signal
import subprocess
import sys
import threading
from contextlib import suppress
from typing import Any, BinaryIO

from core.api import process
from core.api.types import ApiError
from engine.api import context, journal

from ..messages import msg
from ..types import McpCalled, McpServer
from . import declared

_GRACE = 3
"""Seconds a server has to end by itself."""


class Proxy:
    """Server whose requests pass only for an allowed role of the current step."""

    def __init__(self, name: str, requests: BinaryIO, answers: BinaryIO) -> None:
        self._name = name
        self._configured = name in declared.configured()
        self._server = declared.mcp(name)
        self._requests = requests
        self._answers = answers
        self._lock = threading.Lock()
        self._left = threading.Event()   # агент закрыл stdin

    # Сервер живет, пока агент держит stdin, поэтому core.api.process, который ждет конца команды, здесь не подходит.
    def run(self) -> None:
        """Passes messages between the agent and the server until one of them ends."""
        for variable in self._server.get("env", []):
            if not os.environ.get(variable):
                raise ApiError(msg("server_no_env", self._name, variable))
        root = process.run(["git", "rev-parse", "--show-toplevel"])["output"].strip()
        server = subprocess.Popen(self._server["run"], shell=True, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  start_new_session=True)
        try:
            assert server.stdin and server.stdout
            # Поток-демон: чтение stdin агента не прервать, а сервер может кончиться раньше агента.
            threading.Thread(target=contextvars.copy_context().run, args=(self._feed, server, server.stdin), daemon=True).start()
            for line in server.stdout:
                self._answer(line)
            code = server.wait()
        finally:
            _stop(server)
        if code and not self._left.is_set():   # после ухода агента сервер завершает прокси, и код ничего не значит
            raise ApiError(msg("server_ended", self._name, code))

    def _feed(self, server: subprocess.Popen[bytes], sink: BinaryIO) -> None:
        """Gives the server what the agent sends and ends it after the agent."""
        try:
            with sink:
                for line in self._requests:
                    if passed := self._passed(line):
                        sink.write(passed)
                        sink.flush()
                self._left.set()
        except BrokenPipeError:   # сервер кончился раньше
            pass
        finally:
            _stop(server, _GRACE)

    # Серверу идет разобранное сообщение, а не строка агента: ключ-двойник сервер прочитал бы иначе, чем прокси.
    def _passed(self, line: bytes) -> bytes | None:
        """Returns the message for the server or answers the agent with a refusal."""
        try:
            message = json.loads(line)
        except ValueError:
            message = None
        if not isinstance(message, dict):
            self._refuse(None, msg("mcp_not_a_message"))
            return None
        if reason := self._refusal(message):
            if "id" in message:
                self._refuse(message["id"], reason)
            return None
        return json.dumps(message).encode() + b"\n"

    def _refusal(self, message: dict[str, Any]) -> str | None:
        """Returns why a message may not pass and records a call of a tool."""
        method = str(message.get("method"))
        if "method" not in message or _is_open(method):
            return None
        role, reason = "", None
        try:
            role = context.current()["role"]
            if not declared.allows(self._present(), role):
                reason = msg("server_role", role, self._name)
        except Exception as error:   # чего движок не смог, то вызов не разрешает
            reason = str(error) or type(error).__name__
        if method == "tools/call":
            params = message.get("params")
            called: McpCalled = {"server": self._name, "tool": str(params.get("name")) if isinstance(params, dict) else "",
                                 "role": role, "allowed": reason is None}
            if reason:
                called["reason"] = reason
            try:
                journal.emit("tools/mcp.called", called)
            except Exception as error:   # без записи в журнал вызов не идет
                reason = reason or str(error) or type(error).__name__
        return reason

    # Раздел конфига меняют и при открытой сессии. Расширения и модули отвечают один раз, при старте: срока у их ответа нет, и за
    # зависшим встали бы все запросы агента.
    def _present(self) -> McpServer:
        """Returns the server as the config declares it now."""
        if self._name in declared.configured():
            return declared.mcp(self._name)
        if self._configured:
            raise ApiError(msg("server_unknown", self._name, ""))
        return self._server

    def _refuse(self, id: Any, reason: str) -> None:
        error = {"jsonrpc": "2.0", "id": id, "error": {"code": -32000, "message": reason}}
        self._answer(json.dumps(error).encode() + b"\n")

    def _answer(self, line: bytes) -> None:
        with self._lock:
            self._answers.write(line)
            self._answers.flush()


def _stop(server: subprocess.Popen[bytes], wait: float = 0) -> None:
    """Ends a server that has not ended in time and everything it has started."""
    with suppress(subprocess.TimeoutExpired):
        server.wait(wait)
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(server.pid)], capture_output=True, check=False)
        return
    with suppress(ProcessLookupError, PermissionError):   # группы уже нет
        os.killpg(server.pid, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            server.wait(_GRACE)
        os.killpg(server.pid, signal.SIGKILL)


# Данных сервера эти сообщения не несут, а агент шлет их при старте сессии, до запуска.
def _is_open(method: str) -> bool:
    return method in ("initialize", "ping", "logging/setLevel") or method.startswith("notifications/") or method.endswith("/list")
