"""agents.permissions: rights of a role as arguments and rules of Codex."""

import json
import os
import re
import shlex
from collections.abc import Collection, Iterable
from pathlib import Path

from core.api import ActionResult
from modules.agents.types import Permission, PermissionsIn, PermissionsOut

from ..messages import msg

_COMMAND = re.compile(r"Bash\((.+?)(?::\*| \*)?\)")
_NOT_PLAIN = re.compile(r"[*?\[;&|<>`$\n]")
_REPORT = ["ah", "workflow", "report"]


# Запрет, который Codex не удержит, - отказ: молча снятый запрет опаснее.
def permissions(i: PermissionsIn) -> ActionResult[PermissionsOut]:
    denied = []
    for entry in i.get("deny", []):
        command = _COMMAND.fullmatch(entry)
        if command is None or _NOT_PLAIN.search(command[1]):
            return {"status": "error", "cause": msg("codex_denial", entry)}
        denied.append(_rule(shlex.split(command[1]), "forbidden"))
    return {"status": "success", "data": rights(i["role"], i["allow"], denied)}


def rights(role: str, allow: Collection[Permission], denied: Iterable[str] = ()) -> PermissionsOut:
    """Returns the arguments and the file of rules of a role."""
    rules = [_rule(_REPORT, "allow"), *denied]
    path = home() / "rules" / f"ah-{role}-{os.getpid()}.rules"   # каталог общий у запусков, которые идут рядом
    return {"args": _arguments(allow), "files": {str(path): "".join(f"{rule}\n" for rule in rules)}}


def home() -> Path:
    """Returns the directory of Codex."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _rule(words: list[str], decision: str) -> str:
    return f'prefix_rule(pattern = {json.dumps(words, ensure_ascii=False)}, decision = "{decision}")'


# Без правки и оболочки песочница оставляет запись только во временный каталог: туда роль кладет отчет, а сдает его команда,
# которую правило выпускает из песочницы.
def _arguments(allow: Collection[Permission]) -> list[str]:
    """Returns the arguments that give rights to a session."""
    if {"edit", "shell"} & set(allow):
        found = ["--sandbox", "danger-full-access"]
    else:
        writes = '{":root"="read",":tmpdir"="write",":slash_tmp"="write"}'
        found = ["-c", 'default_permissions="ah"', "-c", f"permissions.ah.filesystem={writes}"]
    if "subagent" not in allow:
        found += ["-c", "features.multi_agent=false"]
    if "network" not in allow:
        found += ["-c", 'web_search="disabled"']
    return ["-c", 'approval_policy="never"', *found]
