"""Where a file an agent edits lies."""

from pathlib import Path

from core.api import process
from engine.api import context
from engine.api.types import HookIn, RunView


# Между заданиями - None: ветку запуска называет только шаг агента.
def edited(event: HookIn, run: RunView | None) -> str | None:
    """Tells whether an edit is in the working copy of the task or elsewhere in the project, nothing for other files."""
    if event["event"] != "tool.before" or event["tool"] != "edit" or run is None or "attempt" not in run:
        return None
    kit, copy = next(path for path in Path(context.current()["taskDir"]).resolve().parents if path.name == ".ah"), working_copy()
    file = (copy / event["input"].get("path", "")).resolve()
    # В .ah/ лежат отчеты и файлы запуска, но и отдельная рабочая копия задачи.
    if file.is_relative_to(copy):
        return None if file.is_relative_to(copy / ".ah") else "copy"
    return "project" if file.is_relative_to(kit.parent) and not file.is_relative_to(kit) else None


# Хук идет в каталоге сессии, а она при отдельной копии остается в основном клоне, и workdir шага называет его.
def working_copy() -> Path:
    """Returns the working copy where the branch of the run stands."""
    step = context.current()
    for copy in process.run(["git", "worktree", "list", "--porcelain"])["output"].split("\n\n"):
        lines = copy.splitlines()
        if f"branch refs/heads/{step['branch']}" in lines:
            return Path(lines[0].removeprefix("worktree ")).resolve()
    return Path(step["workdir"]).resolve()
