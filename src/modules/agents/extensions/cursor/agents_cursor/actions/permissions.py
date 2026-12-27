"""agents.permissions: rights of a role as a config of the CLI of Cursor."""

import json
import os
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from core.api import ActionResult
from modules.agents.types import Permission, PermissionsIn, PermissionsOut

from ..messages import msg

_TOKENS: dict[Permission, tuple[str, ...]] = {
    "read": ("Read(**)",), "search": ("Read(**)",), "edit": ("Write(**)",), "shell": ("Shell(*)",), "network": ("WebFetch(*)",),
    "subagent": (), "mcp": (),
}
_COMMAND = re.compile(r"Bash\((\S+?)(?: (.+?))?(:\*| ?\*)?\)")
_NOT_PLAIN = re.compile(r"[:;&|<>`$\n]")


# Запрет, который Cursor не удержит, - отказ: молча снятый запрет опаснее.
def permissions(i: PermissionsIn) -> ActionResult[PermissionsOut]:
    denied = {entry: _token(entry) for entry in i.get("deny", [])}
    if lost := next((entry for entry, token in denied.items() if token is None), None):
        return {"status": "error", "cause": msg("cursor_denial", lost)}
    text = settings(i["allow"], [token for token in denied.values() if token])
    return {"status": "success", "data": {"args": [], "files": {str(directory() / "cli-config.json"): text}}}


def directory() -> Path:
    """Returns the directory with the config of the CLI."""
    if own := os.environ.get("CURSOR_CONFIG_DIR"):
        return Path(own)
    shared = os.environ.get("XDG_CONFIG_HOME")
    return Path(shared) / "cursor" if shared else Path.home() / ".cursor"


# Без --force CLI отклоняет все, чего здесь нет. Отчет сдает любая роль, и файл отчета ей нужно где-то записать. Запреты
# человека остаются, его разрешения роли не достаются.
def settings(allow: Iterable[Permission], deny: Iterable[str], servers: Iterable[str] = ()) -> str:
    """Returns the config of the CLI with the rights of a session."""
    try:
        found: dict[str, Any] = json.loads((directory() / "cli-config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {"version": 1}
    own = found.get("permissions", {}).get("deny", [])
    tokens = [token for permission in allow for token in _TOKENS[permission]]
    tokens += ["Shell(ah:workflow report*)", f"Write({Path(tempfile.gettempdir()).as_posix()}/**)", *(f"Mcp({name}:*)" for name in servers)]
    return json.dumps({**found, "permissions": {"allow": list(dict.fromkeys(tokens)), "deny": [*own, *deny]}})


def _token(entry: str) -> str | None:
    """Returns a denial in the form of Cursor."""
    if entry in ("Edit", "Write"):
        return "Write(**)"
    if entry == "WebFetch":
        return "WebFetch(*)"
    command = _COMMAND.fullmatch(entry)
    if command is None or _NOT_PLAIN.search(f"{command[1]}{command[2] or ''}"):
        return None
    return f"Shell({command[1]}{f':{command[2]}' if command[2] else ''}{'*' if command[2] and command[3] else ''})"
