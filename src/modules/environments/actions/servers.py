"""environments.servers: MCP servers of the environments by name."""

import re
import shlex
from typing import Any

from core.api import ActionResult, config
from core.api.types import Empty

from ..stand import settings


def servers(i: Empty) -> ActionResult[dict[str, Any]]:
    data: dict[str, Any] = {}
    for name in config.get("environments"):
        found = settings.environment(name)
        if "server" in found:
            data[found["server"]] = {"kind": "mcp", "run": f"ah environments serve {_quoted(name)}"}
    return {"status": "success", "data": data}


# Строку исполняет оболочка, а cmd.exe одинарных кавычек не знает. Внутри двойных sh подставил бы $ и `.
def _quoted(word: str) -> str:
    quoted = shlex.quote(word)
    return quoted if quoted == word or re.search(r'["$`\\]', word) else f'"{word}"'
