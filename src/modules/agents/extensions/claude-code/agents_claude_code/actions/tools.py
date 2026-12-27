"""Tools of Claude Code as hooks and transcripts name them."""

import re
from typing import Any

_EDITS = {"Edit", "Write", "NotebookEdit"}
_CODE = re.compile(r"(?:Error: )?Exit code (\d+)")


def tool(name: str, given: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Returns the common name and input of a tool."""
    if name not in _EDITS:
        return name, given
    return "edit", {**given, "path": given.get("file_path") or given.get("notebook_path", "")}


# Отдельного поля с кодом нет: ненулевой стоит в начале ошибки. Код 1, который ошибкой не считается, например у grep без
# совпадений, поясняет returnCodeInterpretation. Команда в фоне еще идет, у прерванной и запрещенной кода нет.
def exit_code(response: Any, error: str | None = None) -> int | None:
    """Returns the exit code of a shell command, nothing when the agent has not told it."""
    if error is not None:
        found = _CODE.match(error)
        return int(found[1]) if found else None
    if isinstance(response, dict):
        if response.get("interrupted") or response.get("backgroundTaskId"):
            return None
        return 1 if response.get("returnCodeInterpretation") else 0
    return None
