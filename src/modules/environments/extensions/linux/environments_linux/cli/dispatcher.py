#!/usr/bin/env python3
"""Dispatcher on the host: a request from entry.sh on stdin, ExecOut on stdout, root by sudo."""

# Файл стоит на хосте без комплекта, Python там бывает старше, чем у ah. Просьбе не верит: ключ SSH есть у агента.

from __future__ import annotations

import base64
import json
import re
import signal
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_SECONDS = 55
_SECONDS_OF_PART = 10
_MOST = 32 * 1024 * 1024
_MOST_ASKED = 64 * 1024
_TAIL = 2000
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}")
_SINCE = re.compile(r"[1-9][0-9]{0,5}[smh]")
_LINES = re.compile(r"[1-9][0-9]{0,3}|10000")


def main() -> int:
    tools: dict[str, Callable[..., str]] = {
        "repository_read": repository_read, "stand_status": stand_status, "workload_logs": workload_logs}
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, _SECONDS)
    code = 0
    try:
        asked = sys.stdin.buffer.read(_MOST_ASKED + 1)
        if len(asked) > _MOST_ASKED:
            raise ValueError(msg("dispatch_request_large", _MOST_ASKED))
        request = json.loads(base64.b64decode(asked, validate=True))
        if request["tool"] not in tools:
            raise _denied("tool", request["tool"])
        stand = json.loads((_HERE / "stand.json").read_text(encoding="utf-8"))
        output = tools[request["tool"]](stand, **request["args"])
    except Exception as error:
        output, code = f"{type(error).__name__}: {error}", 1
    signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps({"output": output, "exitCode": code}))
    return code


def repository_read(stand: dict[str, Any], /, path: str | None = None, prefix: str = "") -> str:
    with zipfile.ZipFile(_required(stand, "repository")) as archive:
        found: dict[str, Any] = {"commit": archive.comment.decode()}
        names = [name for name in archive.namelist() if not name.endswith("/")]
        if path is None:
            return json.dumps({**found, "paths": [name for name in names if name.startswith(prefix)]}, ensure_ascii=False)
        if path not in names:
            raise _denied("path", path)
        if archive.getinfo(path).file_size > _MOST:
            raise ValueError(msg("dispatch_large", _MOST))
        content = archive.read(path)
    try:
        body, encoding = content.decode(), "utf-8"
    except UnicodeDecodeError:
        body, encoding = base64.b64encode(content).decode(), "base64"
    return json.dumps({**found, "path": path, "encoding": encoding, "content": body}, ensure_ascii=False)


def stand_status(stand: dict[str, Any], /, section: str = "host_status") -> str:
    sections = {"host_status": _host, "workloads": _workloads, "backup_status": _backups}
    if section not in sections:
        raise _denied("section", section)
    return json.dumps(sections[section](stand), ensure_ascii=False)


def workload_logs(stand: dict[str, Any], /, kind: str, target: str, namespace: str | None = None, container: str | None = None,
                  lines: str = "200", since: str = "1h", previous: str = "false") -> str:
    _fits("target", _NAME, target)
    window = ["--tail", _fits("lines", _LINES, lines), "--since", _fits("since", _SINCE, since)]
    if kind == "docker":
        _required(stand, "docker")
        return _run("docker", "logs", *window, target)
    if kind != "kubernetes":
        raise _denied("kind", kind)
    command, spaces = _kubernetes(stand)
    space = spaces[0] if namespace is None else namespace
    if space not in spaces:
        raise _denied("namespace", space)
    if previous not in ("true", "false"):
        raise _denied("previous", previous)
    chosen = ["-c", _fits("container", _NAME, container)] if container is not None else []
    return _run(*command, "logs", "-n", space, target, *window, *chosen, *(["--previous"] if previous == "true" else []))


def msg(key: str, *values: object) -> str:
    texts = dict(re.findall(r"^MSG_(\w+)='([^']*)'$", (_HERE / "messages.env").read_text(encoding="utf-8"), re.MULTILINE))
    return str(texts[key] % values)


def _late(*_: object) -> None:
    raise TimeoutError(msg("dispatch_late", _SECONDS))


def _denied(name: str, value: object) -> ValueError:
    return ValueError(msg("dispatch_denied", name, json.dumps(value)))


def _required(stand: dict[str, Any], name: str) -> Any:
    if not stand.get(name):
        raise ValueError(msg("dispatch_unset", name))
    return stand[name]


def _host(stand: dict[str, Any]) -> dict[str, Any]:
    status = {"uptime": _part("uptime"), "memory": _part("free", "-b"), "disk": _part("df", "-h")}
    if stand.get("units"):
        # Код не 0 - есть юнит, который не работает.
        status["services"] = _part("systemctl", "is-active", "--", *_strings("units", stand["units"]), check=False)
    _some(status.values())
    return status


def _workloads(stand: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    pods: dict[str, Any] = {}
    if stand.get("docker"):
        found["containers"] = _part("docker", "ps", "--format", "{{.Names}}\t{{.Status}}\t{{.Image}}")
    if stand.get("kubernetes"):
        command, spaces = _kubernetes(stand)
        pods = {space: _part(*command, "get", "pods", "-n", space, "-o", "wide") for space in spaces}
    if not found and not pods:
        raise ValueError(msg("dispatch_unset", "docker, kubernetes"))
    _some([*found.values(), *pods.values()])
    return {**found, "pods": pods} if pods else found


def _backups(stand: dict[str, Any]) -> dict[str, Any]:
    backups = _required(stand, "backups")
    marks = {mark: Path(backups["directory"], _fits("backups.marks", _NAME, mark))
             for mark in _strings("backups.marks", backups["marks"])}
    return {mark: file.read_text(encoding="utf-8", errors="replace").strip() if file.is_file() else None
            for mark, file in marks.items()}


def _fits(name: str, pattern: re.Pattern[str], value: str) -> str:
    if not pattern.fullmatch(value):
        raise _denied(name, value)
    return value


def _run(*command: str, check: bool = True) -> str:
    """Returns what a program prints, its errors included."""
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        assert process.stdout
        try:
            output = process.stdout.read(_MOST + 1)
            if len(output) > _MOST:
                raise ValueError(msg("dispatch_large", _MOST))
            code = process.wait()
        finally:
            process.kill()   # срок диспетчера обрывает чтение, а выход из with ждет конца программы
    text: str = output.decode(errors="replace")
    if check and code:
        raise ValueError(msg("dispatch_failed", command[0], code, text.strip()[-_TAIL:]))
    return text


def _kubernetes(stand: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Returns the kubectl command and the namespaces that may be read."""
    section = _required(stand, "kubernetes")
    return _strings("kubernetes.command", section["command"]), _strings("kubernetes.namespaces", section["namespaces"])


def _part(*command: str, check: bool = True) -> Any:
    """Returns what a program prints or its error, so the rest of the host is still read."""
    left, _ = signal.setitimer(signal.ITIMER_REAL, 0)
    seconds = min(left - 1, _SECONDS_OF_PART)
    end = time.monotonic() + left
    try:
        if seconds < 1:
            return {"error": msg("dispatch_late", _SECONDS)}
        signal.setitimer(signal.ITIMER_REAL, seconds)
        return _run(*command, check=check)
    except TimeoutError:
        return {"error": msg("dispatch_part_late", command[0])}
    except (OSError, ValueError) as error:
        return {"error": str(error)}
    finally:
        signal.setitimer(signal.ITIMER_REAL, max(1, end - time.monotonic()))


# В строке "app" нашлось бы и пространство имен "ap".
def _strings(name: str, value: Any) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
        raise ValueError(msg("dispatch_not_list", name))
    return value


def _some(parts: Iterable[Any]) -> None:
    """Refuses when every part is an error."""
    if all(isinstance(part, dict) for part in parts):
        raise ValueError("; ".join(part["error"] for part in parts))


if __name__ == "__main__":
    sys.exit(main())
