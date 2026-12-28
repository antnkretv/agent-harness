"""agents.permissions: rights of a role as arguments of Claude Code."""

import tempfile
from collections.abc import Iterable
from pathlib import Path

from core.api import ActionResult
from modules.agents.types import Permission, PermissionsIn, PermissionsOut

_TOOLS: dict[Permission, tuple[str, ...]] = {
    "read": ("Read",), "search": ("Grep", "Glob"), "edit": ("Edit", "Write", "NotebookEdit"), "shell": ("Bash",),
    "subagent": ("Agent",), "network": ("WebFetch", "WebSearch"), "mcp": (),
}


def permissions(i: PermissionsIn) -> ActionResult[PermissionsOut]:
    return {"status": "success", "data": {"args": arguments(i["allow"], i.get("deny", [])), "files": {}}}


# dontAsk отклоняет все, что не разрешено, кроме субагентов: их закрывает только запрет. Отчет сдает любая роль, и файл отчета
# ей нужно где-то записать.
def arguments(allow: Iterable[Permission], deny: Iterable[str], servers: Iterable[str] = ()) -> list[str]:
    """Returns the arguments that give rights to a session."""
    allow = set(allow)
    allowed = [tool for permission, tools in _TOOLS.items() if permission in allow for tool in tools]
    allowed += ["Bash(ah workflow report:*)", f"Edit(/{Path(tempfile.gettempdir()).as_posix()}/**)", *(f"mcp__{name}" for name in servers)]
    denied = [*deny, *([] if "subagent" in allow else _TOOLS["subagent"])]
    return ["--permission-mode", "dontAsk", "--allowedTools", ",".join(allowed),
            *(["--disallowedTools", ",".join(denied)] if denied else [])]
