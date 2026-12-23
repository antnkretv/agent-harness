"""Run in work: its state, its files with the present config and its events."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from core.api.types import TextRef
from core.config import current
from core.config.effective import Config
from core.registry import calls
from core.registry.declarations import Owner

from ..api.types import Event
from ..definition.places import workflow_named
from ..definition.snapshot import restore
from ..journal.log import Draft, Journal, Warn
from .copy import enter
from .scope import Scope
from .state import Run


class Live:
    """Run this process leads."""

    def __init__(self, config: Config, journal: Journal, run: Run, warn: Warn) -> None:
        self.journal = journal
        self.run = run
        self.warn = warn
        self.agent: str | None = None   # агент, который прислал событие
        self.rejected = False           # отчет этого вызова не принят
        self.failed = False             # запуск остановила ошибка этого вызова, а не прежнего
        self.only = False               # остановиться после идущего шага: дальше ведет процесс, который запустил агента
        self._take(config)

    @property
    def workdir(self) -> Path:
        """Working copy of the run."""
        return self.config.project.workdir

    @property
    def workflow(self) -> Owner:
        """Workflow of the run by its snapshot."""
        return self.scope.workflow

    # Модель называет только агент режима headless.
    def emit(self, *drafts: Draft, model: str | None = None) -> list[Event]:
        """Writes events of the run, takes them into its state and returns them."""
        with self.journal.writing() as group:
            written = self.journal.append(group, self.common(drafts, model), drafts)
        self.run.apply(item.whole for item in written)
        self.failed = self.failed or any(draft.type == "engine/run.blocked" and draft.data["cause"] == "error" for draft in drafts)
        if calls.implementers(self.config, "event"):
            for event, _ in written:
                calls.call_each(self.config, "event", {"event": event, "text": event["type"]})
        return [event for event, _ in written]

    # Событие, которое записало ветку, уже несет ее метку.
    def common(self, drafts: Sequence[Draft], model: str | None = None) -> dict[str, Any]:
        """Returns the common fields of events of the run."""
        name = self.scope.kind_name("branch")
        given = next((draft.data["data"][name] for draft in drafts if name and draft.data.get("data", {}).get(name)), None)
        return {"run": self.run.id, "source": self.run.source, "workflow": self.run.workflow, "branch": given or self.run.branch,
                "issue": str(self.run.inputs.get("issue") or ""), "agent": self.agent or self.run.agent, "model": model}

    def keep(self, text: str) -> TextRef:
        """Stores a long text."""
        return self.journal.keep(self.run.id, text)

    # Содержимое файлов берется сразу: файл позже изменится.
    def versioned(self, values: dict[str, Any]) -> dict[str, Any]:
        """Returns new values of the data with their versions and the contents of their files."""
        if not values:
            return {}
        files = {name: self.keep(text) for name, text in contents(self.scope.data, values, self.workdir).items()}
        return {"data": values, "versions": {name: self.run.versions.get(name, 0) + 1 for name in values},
                **({"files": files} if files else {})}

    # Ветка могла переехать, а конфиг и файлы проекта - измениться.
    def move(self) -> None:
        """Goes to the working copy where the branch of the run stands."""
        told = enter(self.config.project, self.run.branch)
        if told:
            self.warn(told)
        self._take(current.valid())

    def _take(self, config: Config) -> None:
        """Puts the files of the run over the present config."""
        self.config = config
        refs = self.run.snapshot
        restore(config, self.run.workflow, {path: self.journal.text(ref) or "" for path, ref in refs.items()})
        self.scope = Scope(config, workflow_named(config.owners, self.run.workflow), self.run)


def contents(declared: Any, data: dict[str, Any], workdir: Path) -> dict[str, str]:
    """Returns the texts of the files the data with file: true point to."""
    found = {}
    for name, value in data.items():
        if declared.get(name, {}).get("file") and isinstance(value, str) and value and len(value) < 1000 and "\n" not in value:
            path = workdir / value
            try:
                if path.is_file():
                    found[name] = path.read_text(encoding="utf-8", errors="replace")
            except (OSError, ValueError):   # это текст, а не путь
                continue
    return found
