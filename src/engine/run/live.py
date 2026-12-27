"""Run in work: its state, its files with the present config and its events."""

import os
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from core.api.types import TextRef
from core.config import current
from core.config.effective import Config
from core.lib.mask import mask, mask_json
from core.lib.process import Late
from core.lib.refusal import INVALID, Refusal
from core.registry import calls
from core.registry.declarations import Owner

from ..api.types import Event
from ..definition.places import stages, workflow_named
from ..definition.snapshot import files, restore
from ..journal.declared import draft
from ..journal.log import Draft, Journal, Warn, Writer, Written, branch_in, records_in
from ..messages import msg
from .copy import enter
from .launch import has_code
from .limit import limited
from .scope import Scope
from .state import Run, summary

_DELIVERY = "10s"
_late: set[Path] = set()   # подписчики, которые в этом процессе не ответили в срок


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
        self.brief = False              # остановиться перед шагом, который может идти долго: дальше ведет ah workflow next
        self._held: list[tuple[list[Written], Callable[[Writer], dict[str, Any]]]] | None = None   # события, о которых еще не сказано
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
        name = self.scope.kind_name("branch")
        # Событие, которое записало ветку, уже несет ее метку.
        branch = next((draft.data["data"][name] for draft in drafts if name and draft.data.get("data", {}).get(name)), None)

        def shared(group: Writer) -> dict[str, Any]:
            return common(self.run, group, branch, self.agent, model)

        with self.journal.writing() as group:
            written = self.journal.append(group, shared(group), drafts)
        self.run.apply(item.whole for item in written)
        self.failed = self.failed or any(draft.type == "engine/run.blocked" and draft.data["cause"] == "error" for draft in drafts)
        if self._held is None:
            self._deliver(written, shared)
        else:
            self._held.append((written, shared))
        return [event for event, _ in written]

    # Решение без своего последствия осталось бы навсегда: повтор той же команды нового в нем не увидит.
    @contextmanager
    def together(self) -> Iterator[None]:
        """Writes the events emitted inside as one group and tells the subscribers of them after it."""
        if self._held is not None:
            yield
            return
        held = self._held = []
        try:
            with self.journal.together():
                yield
        finally:
            self._held = None
        for written, shared in held:
            self._deliver(written, shared)

    # Со значением из журнала сравнивают то, что он бы записал.
    def hidden(self, value: Any) -> Any:
        """Returns a value the way the journal keeps it."""
        return mask_json(value, self.config.secret_values())

    def reread(self) -> None:
        """Takes the events other processes have written."""
        self.run = self.scope.run = Run(self.run.id, self.journal.whole(self.run.id))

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
        told = enter(self.config.project, self.run.branch, self.run.id)
        if told:
            self.warn(told)
        self._take(current.valid())

    # Уборка после мержа удаляет копию, в которой идет запуск.
    def stand(self) -> None:
        """Goes to the main clone when a step has removed the working copy."""
        if not self.workdir.is_dir():
            os.chdir(self.config.project.root)
            self._take(current.valid())

    def _deliver(self, written: Sequence[Written], shared: Callable[[Writer], dict[str, Any]]) -> None:
        """Tells the subscribers of events and takes their answers."""
        self.run.apply(item.whole for item in delivered(self.config, self.journal, written, shared, self.warn))

    def _take(self, config: Config) -> None:
        """Puts the files of the run over the present config."""
        self.config = config
        self.scope = Scope(config, restored(config, self.journal, self.run), self.run)


def restored(config: Config, journal: Journal, run: Run) -> Owner:
    """Puts the files a run goes by into a config and returns its workflow."""
    texts = {path: journal.text(ref) or "" for path, ref in run.snapshot.items()}
    # С закрытым секретом снимок уже не тот файл, по которому запуск начат: годится нынешний, если он не менялся.
    for path in run.hidden if run.workflow in config.owners else ():
        workflow = workflow_named(config.owners, run.workflow)
        file = files(workflow, (stage for _, stage in stages(config, workflow))).get(path)
        text = file.read_text(encoding="utf-8") if file and file.is_file() else ""
        if mask(text, config.secret_values()) != texts[path]:
            raise Refusal(INVALID, msg("workflow_secret", run.id, path))
        texts[path] = text
    restore(config, run.workflow, texts)
    return workflow_named(config.owners, run.workflow)


# Хук мог прочесть запуск до того, как другой процесс перевел его на другую ветку, поэтому ветку говорит журнал.
def common(run: Run, group: Writer, branch: str | None = None, agent: str | None = None, model: str | None = None) -> dict[str, Any]:
    """Returns the common fields of events of a run."""
    return {"run": run.id, "source": run.source, "workflow": run.workflow, "branch": branch or branch_in(group, run.id),
            "task": run.task, "agent": agent or run.agent, "model": model}


# Файлы workflow этим событиям не нужны: их могло уже не быть ни в проекте, ни в этой рабочей копии.
def note(config: Config, journal: Journal, run: Run, warn: Warn, found: Draft, agent: str | None = None,
         wanted: Callable[[Run], bool] = lambda present: True) -> None:
    """Writes an event of a run nobody leads here unless the run as it is now does not want it."""
    def shared(group: Writer) -> dict[str, Any]:
        return common(run, group, agent=agent)

    with journal.writing() as group:
        if not wanted(Run(run.id, records_in(group, run.id))):
            return
        written = journal.append(group, shared(group), [found])
    delivered(config, journal, written, shared, warn)


# Ответ подписчика подписчикам не идет: два подписчика отвечали бы друг другу без конца. Доставка идет под блокировкой запуска,
# поэтому подписчика, который не ответил в срок, этот процесс больше не спрашивает.
def delivered(config: Config, journal: Journal, written: Sequence[Written], shared: Callable[[Writer], dict[str, Any]],
              warn: Warn) -> list[Written]:
    """Gives events to the modules that subscribe to them and writes the events they answer with."""
    # Кода подписчика в выпуске еще может не быть.
    owners = [owner for owner in calls.implementers(config, "event").values() if has_code(owner, "event")]
    answers = []
    for event, _ in written:
        for owner in (owner for owner in owners if owner.dir not in _late):
            try:
                told = limited(_DELIVERY, partial(calls.invoke, config, owner, "event", {"event": event, "text": event["type"]}))
            except Late:
                warn(f"{owner.id}: {event['type']}: {msg('step_timeout', _DELIVERY)}")
                _late.add(owner.dir)
                continue
            result: dict[str, Any] = mask_json(told, config.secret_values())
            if result["status"] != "success":
                cause = result.get("cause") or summary(result.get("findings", [])) or result["status"]
                warn(f"{owner.id}: {event['type']}: {cause}")
            for given in result.get("events", []):
                answer, wrong = draft(config, given["type"], given["data"], event.get("stage"), event.get("step"))
                if wrong:
                    warn(f"{owner.id}: {wrong}")
                else:
                    answers.append(answer)
    if not answers:
        return []
    with journal.writing() as group:
        return journal.append(group, shared(group), answers)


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
