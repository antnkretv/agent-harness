from __future__ import annotations

import ast

from .context import KIT, msg
from .source import tree_files

SHARED = ("git", "git_run", "msg", "say", "warn", "fail", "file_hash")
OWNERS = ("payload/.harness/lib/", "payload/.harness/scripts/ci_common.py")
APART = ("payload/.harness/ah.py", "payload/.harness/utils/mcp-stand/")


def defined(path: str) -> dict[str, int]:
    found = {}
    for node in ast.parse((KIT / path).read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = node.lineno
        elif isinstance(node, ast.Assign):
            found.update((target.id, node.lineno) for target in node.targets if isinstance(target, ast.Name))
    return {name: line for name, line in found.items() if name in SHARED}


def wrapper_problems() -> list[str]:
    """Общая обертка скриптов комплекта живет в lib/ или ci_common.py: копия в остальном payload/ расходится
    с ней молча. Загрузчик и стенд MCP работают без lib/ и держат свою копию."""
    sources = [path for path in tree_files() if path.startswith("payload/") and path.endswith(".py")]
    owned = {name: path for path in sources if path.startswith(OWNERS) for name in defined(path)}
    return [msg("kit_wrapper_copy", path, line, name, owned[name]) for path in sources
            if not path.startswith(OWNERS + APART) for name, line in defined(path).items() if name in owned]
