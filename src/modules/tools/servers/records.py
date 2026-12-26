"""Records of ah tools mcp serve in the user files of agents."""

import json
import os
import re
import shutil
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.api import config
from core.api.types import ApiError

from ..messages import msg

_WAIT = 10
"""Seconds to wait for another ah that changes the same file."""


@dataclass(frozen=True)
class AgentFile:
    """User file where an agent keeps its MCP servers."""

    agent: str
    path: Path
    key: str

    def has(self, name: str) -> bool:
        """Tells whether the file has the record of a server that ah made."""
        return _is_own(self._servers(self._read()[1]).get(name), name)

    def taken(self, name: str) -> bool:
        """Tells whether the user gave the name to a server of their own."""
        servers = self._servers(self._read()[1])
        return name in servers and not _is_own(servers[name], name)

    def with_server(self, name: str) -> str:
        """Returns the text of the file with the record of a server."""
        text, content = self._read()
        servers = self._servers(content)
        if name in servers:
            if not _is_own(servers[name], name):
                raise ApiError(msg("agent_record_foreign", self.path, name))
            return text
        content[self.key] = {**servers, name: _record(name)}
        if self._is_toml:
            record = "\n".join(f"{key} = {json.dumps(value)}" for key, value in _record(name).items())
            text = f"{text.rstrip()}\n\n[{self.key}.{_toml_key(name)}]\n{record}\n".lstrip()
        return self._checked(name, text, content)

    def without_server(self, name: str) -> str:
        """Returns the text of the file without the record of a server."""
        text, content = self._read()
        self._servers(content).pop(name, None)
        if self._is_toml:
            table = rf"^\[{re.escape(self.key)}\.{re.escape(_toml_key(name))}[\].].*\n(?:(?![ \t]*[\[#]).*\n?)*"
            text = re.sub(table, "", text, flags=re.MULTILINE)
        return self._checked(name, text, content)

    def add(self, name: str) -> None:
        """Writes the record of a server."""
        self._change(name, self.with_server)

    def remove(self, name: str) -> None:
        """Removes the record of a server."""
        self._change(name, self.without_server)

    @property
    def _is_toml(self) -> bool:
        return self.path.suffix == ".toml"

    def _servers(self, content: dict[str, Any]) -> dict[str, Any]:
        servers = content.get(self.key, {})
        if not isinstance(servers, dict):
            raise ApiError(msg("agent_section_invalid", self.path, self.key))
        return servers

    def _read(self) -> tuple[str, dict[str, Any]]:
        try:
            text = self.path.read_text(encoding="utf-8")
            content = tomllib.loads(text) if self._is_toml else json.loads(text or "{}")
        except FileNotFoundError:
            return "", {}
        except ValueError as error:
            raise ApiError(msg("agent_file_unread", self.path, error)) from None
        if not isinstance(content, dict):
            raise ApiError(msg("agent_file_no_object", self.path))
        return text, content

    # Правка TOML текстом сохраняет комментарии пользователя, поэтому ее итог сверяется с ожидаемым содержимым.
    def _checked(self, name: str, text: str, content: dict[str, Any]) -> str:
        """Returns the text for the changed content of the file."""
        if not self._is_toml:
            return json.dumps(content, ensure_ascii=False, indent=2) + "\n"
        if not _same_toml(text, content, self.key):
            raise ApiError(msg("agent_file_by_hand", self.path, name))
        return text

    # Временный файл служит и блокировкой: вторая команда ah ждет, пока первая прочтет и заменит файл.
    def _change(self, name: str, edited: Callable[[str], str]) -> None:
        """Replaces the file while no other ah changes it."""
        path = self.path.resolve()   # файл бывает ссылкой на каталог настроек пользователя
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f"{path.name}.ah")
        deadline = time.monotonic() + _WAIT
        while True:
            try:
                descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise ApiError(msg("agent_file_busy", self.path, temp)) from None
                time.sleep(0.05)
        try:
            with open(descriptor, "w", encoding="utf-8") as out:
                out.write(edited(name))
            if path.exists():
                shutil.copymode(path, temp)
            os.replace(temp, path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise


def agent_files() -> list[AgentFile]:
    """Returns the files of enabled agents that say where their servers are."""
    return [AgentFile(name.partition(".")[2], Path(place["file"]).expanduser(), place["key"])
            for name, extension in config.extensions("agents").items()
            if (place := extension.get("capabilities", {}).get("mcp"))]


# Остальные поля записи пользователь меняет сам: например, отключает сервер.
def _is_own(record: Any, name: str) -> bool:
    return isinstance(record, dict) and {key: record.get(key) for key in ("command", "args")} == _record(name)


def _record(name: str) -> dict[str, Any]:
    return {"command": "ah", "args": ["tools", "mcp", "serve", name]}


def _toml_key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)


# Последняя таблица раздела уносит с собой и сам раздел.
def _same_toml(text: str, content: dict[str, Any], key: str) -> bool:
    try:
        return {key: {}, **tomllib.loads(text)} == {key: {}, **content}
    except ValueError:
        return False
