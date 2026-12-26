"""Where a file an agent edits lies."""

from pathlib import Path

from core.api import process
from engine.api import context, journal
from engine.api.types import HookIn, RunView


# Между заданиями - None: ветку запуска называет только шаг агента. В .ah/ лежат отчеты и файлы запуска.
def edited(event: HookIn, run: RunView | None) -> str | None:
    """Tells whether an edit is in the working copy of the task or elsewhere in the project, nothing for other files."""
    if event["event"] != "tool.before" or event["tool"] != "edit" or run is None or "attempt" not in run:
        return None
    own = working_copy(run)
    # Относительный путь агент считает от каталога сессии, в нем же идет хук.
    file = Path(event["input"].get("path", "")).resolve()
    # Копия задачи лежит внутри основного клона, поэтому файл принадлежит самой глубокой.
    place = max((copy for copy in (own, *_copies()) if file.is_relative_to(copy)), key=lambda copy: len(copy.parts), default=None)
    if place is None or file.is_relative_to(place / ".ah"):
        return None
    return "copy" if place == own else "project"


# Хук идет в каталоге сессии, а она при отдельной копии остается в основном клоне, и workdir шага называет его.
def working_copy(run: RunView) -> Path:
    """Returns the working copy where the branch of the run stands."""
    # Контекст шага собирают по всем файлам проекта, для хука это долго, поэтому ветку говорит событие.
    own = {f"refs/heads/{event['branch']}" for event in journal.read(step=run["step"], types=["engine/agent.task.assigned"]) if "branch" in event}
    return next((copy for copy, branch in _copies().items() if branch in own), None) or Path(context.current()["workdir"]).resolve()


def _copies() -> dict[Path, str]:
    """Returns the working copies of the project with their branches."""
    found: dict[Path, str] = {}
    for line in process.run(["git", "worktree", "list", "--porcelain"])["output"].splitlines():
        name, _, value = line.partition(" ")
        if name == "worktree":
            path = Path(value).resolve()
            found[path] = ""
        elif name == "branch":
            found[path] = value
    return found
