"""Leaves edits of a parallel step to its subagents."""

from pathlib import Path

from core.api import process
from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg
from ..trace.paths import inside, project_file
from ..trace.step import parallel, visit


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.before" or event["tool"] != "edit" or "subagent" in event or run is None or "attempt" not in run:
        return None
    work = parallel(visit(run["step"]))
    if work is None or not work.delegated:
        return None
    # Относительный путь агент считает от каталога сессии, в нем же идет хук.
    file = str(Path(event["input"].get("path", "")).absolute())
    if not project_file(_copy(file), file):
        return None
    return {"decision": "deny", "reason": msg("coordinator_denied", work.shown)}


# Сессия стоит в основном клоне, а копия задачи лежит в его .ah/, поэтому файл принадлежит самой глубокой копии.
def _copy(file: str) -> str:
    """Returns the working copy of the project around a file, or the main clone."""
    listed = process.run(["git", "worktree", "list", "--porcelain"])["output"].splitlines()
    copies = [line.removeprefix("worktree ") for line in listed if line.startswith("worktree ")]
    return max((copy for copy in copies if inside(copy, file)), key=len, default=copies[0])
