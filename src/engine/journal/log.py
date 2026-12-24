"""Events of runs in the storage of a project: writing with the common fields, reading and long texts."""

import json
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple, cast

from core.api.types import TextRef
from core.config.effective import Config
from core.lib.mask import mask, mask_json
from core.lib.process import TAIL
from core.registry.declarations import running
from core.storage import Reader as Reader
from core.storage import Writer as Writer

from ..api.types import Event
from ..definition.values import now
from . import state

STARTED = "engine/run.started"
ENDED = ("engine/run.finished", "engine/run.failed", "engine/run.cancelled")

Warn = Callable[[str], None]

_GIVEN = "data:"
_BASE = "baseline:"
_STAGE_EDGES = {"engine/stage.started", "engine/stage.finished", "engine/stage.failed", "engine/stage.restarted", *ENDED}
WITH_BRANCH = (STARTED, "engine/run.resumed", "engine/stage.finished", "engine/stage.failed", "engine/stage.skipped")
_LABELS = ("type", "workflow", "stage", "step", "branch", "issue")


class Draft(NamedTuple):
    """Event before the common fields."""

    type: str
    data: Mapping[str, Any]
    stage: str | None = None
    step: str | None = None
    marks: Mapping[str, Any] = {}
    """What only the engine needs to go on, outside the event."""
    version: int | None = None
    """Version of a type that is not a type of the engine."""


# long - где в data движок заменил длинную строку ссылкой: такую ссылку при чтении не отличить от данных шага.
class Record(NamedTuple):
    """Event as the journal keeps it."""

    event: Event
    long: list[list[str | int]]
    marks: Mapping[str, Any]


class Written(NamedTuple):
    """Event just written."""

    event: Event     # как его печатает журнал
    whole: Record    # с длинными строками


class Journal:
    """Events of all runs of a project."""

    # warn получает предупреждение хранилища о данных другой версии формата
    def __init__(self, directory: Path, secrets: Collection[str] = (), warn: Warn = lambda text: None) -> None:
        self.directory = directory
        self._secrets = secrets
        self._storage = state.opened(directory, warn)
        self._group: Writer | None = None   # идущая общая группа

    # Чтение каталога не создает.
    @contextmanager
    def reading(self) -> Iterator[Reader | None]:
        """Opens a group that reads, or gives nothing when there is no journal yet."""
        if self._group:
            yield self._group
            return
        if not self.directory.is_dir():
            yield None
            return
        with self._storage.reading() as group:
            yield group

    @contextmanager
    def writing(self) -> Iterator[Writer]:
        """Opens a group that writes."""
        if self._group:
            yield self._group
            return
        own_directory(self.directory)
        with self._storage.writing() as group:
            yield group

    @contextmanager
    def together(self) -> Iterator[None]:
        """Makes one group of all the groups opened inside."""
        with self.writing() as group:
            before, self._group = self._group, group
            try:
                yield
            finally:
                self._group = before

    def append(self, group: Writer, common: Mapping[str, Any], drafts: Sequence[Draft]) -> list[Written]:
        """Writes events of a run with the common fields."""
        for draft in drafts:
            if draft.type in _STAGE_EDGES:
                _forget_given(group, common["run"], draft.marks.get("again"))
        if any(draft.type in ENDED for draft in drafts):
            for name in group.values(space := f"{_BASE}{common['run']}"):
                group.remove(space, name)
        return [self._add(group, common, draft) for draft in drafts]

    def records(self, run: str) -> list[Record]:
        """Returns the events of a run in order."""
        with self.reading() as group:
            return _records(group, run)

    def whole(self, run: str) -> list[Record]:
        """Returns the events of a run in order with the long strings the journal has replaced."""
        with self.reading() as group:
            return records_in(group, run) if group else []

    # Порядок - по началу запуска.
    def started(self) -> list[Event]:
        """Returns the first event of every run."""
        with self.reading() as group:
            return [Record(*body).event for body in group.records(labels={"type": [STARTED]})] if group else []

    def keep(self, run: str, text: str) -> TextRef:
        """Stores a long text of a run."""
        with self.writing() as group:
            return self.kept(group, run, text)

    def kept(self, group: Writer, run: str, text: str) -> TextRef:
        """Stores a long text of a run inside a group."""
        text = mask(_sound(text), self._secrets)
        return {"sha256": group.keep(run, text), "tail": text[-TAIL:]}

    # Значения, которые код этапа дал данным: в событие они уйдут вместе с концом этапа.
    def given(self, run: str) -> dict[str, Any]:
        """Returns the values the code of a stage has given to the data."""
        with self.reading() as group:
            return {name: found[-1][1] for name, found in group.values(f"{_GIVEN}{run}").items()} if group else {}

    # Значения прежних шагов остаются под новым: запуск может вернуться к шагу между ними.
    def give(self, run: str, step: str | None, name: str, value: Any) -> None:
        """Keeps a value a step gives to the data of a stage until the end of the stage."""
        space = f"{_GIVEN}{run}"
        with self.writing() as group:
            before = [item for item in group.values(space).get(name, []) if item[0] != step]
            group.put(space, name, [*before, [step, mask_json(json_value(value), self._secrets)]])

    # Находки гейта на базе: коммит базы один, поэтому второй прогон дал бы то же.
    def on_base(self, run: str, key: str) -> list[list[str]] | None:
        """Returns what a gate has found on the base branch."""
        with self.reading() as group:
            return group.values(f"{_BASE}{run}").get(key) if group else None

    def keep_base(self, run: str, key: str, found: list[list[str]]) -> None:
        """Keeps what a gate has found on the base branch until the end of the run."""
        with self.writing() as group:
            group.put(f"{_BASE}{run}", key, mask_json(found, self._secrets))

    def text(self, ref: TextRef) -> str | None:
        """Returns the full text of a reference."""
        with self.reading() as group:
            return group.text(ref["sha256"]) if group else None

    def _add(self, group: Writer, common: Mapping[str, Any], draft: Draft) -> Written:
        run = common["run"]
        long: list[list[str | int]] = []
        data = mask_json(json_value(draft.data), self._secrets)
        version = draft.version or _declared()[draft.type.partition("/")[2]]["version"]
        event = {"time": now(), "run": run, "type": draft.type, "version": version, "source": common["source"],
                 "data": self._shortened(group, run, data, [], long),
                 **{name: value for name, value in {**common, "stage": draft.stage, "step": draft.step}.items() if value}}
        labels = {name: str(event[name]) for name in _LABELS if name in event}
        group.append(run, labels, [event, long, json_value(draft.marks)])
        return Written(cast(Event, event), Record(cast(Event, {**event, "data": data}), [], draft.marks))

    def _shortened(self, group: Writer, run: str, value: Any, path: list[str | int], long: list[list[str | int]]) -> Any:
        """Replaces long strings of a JSON value with references."""
        if isinstance(value, str) and len(value) > TAIL:
            long.append(path)
            return self.kept(group, run, value)
        if isinstance(value, dict):
            return {key: self._shortened(group, run, item, [*path, key], long) for key, item in value.items()}
        if isinstance(value, list):
            return [self._shortened(group, run, item, [*path, index], long) for index, item in enumerate(value)]
        return value


def whole(group: Reader, record: Record) -> Record:
    """Returns an event with the long strings the journal has replaced."""
    if not record.long:
        return record
    event = json.loads(json.dumps(record.event))
    for path in record.long:
        *inside, last = ("data", *path)
        found = event
        for name in inside:
            found = found[name]
        text = group.text(found[last]["sha256"])
        found[last] = found[last]["tail"] if text is None else text
    return Record(event, [], record.marks)


def of_project(config: Config, warn: Warn = lambda text: None) -> Journal:
    """Returns the journal of a project."""
    return Journal(state.directory(config.project), config.secret_values(), warn)


# Ветку меняют только события, которые пишут данные.
def branch_in(group: Reader, run: str) -> str:
    """Returns the present branch of a run."""
    found = group.records(run, {"type": WITH_BRANCH})
    return Record(*found[-1]).event.get("branch", "") if found else ""


def unfinished(group: Reader) -> list[str]:
    """Returns ids of runs without an end in the order of their start."""
    ended = {Record(*body).event["run"] for body in group.records(labels={"type": ENDED})}
    found = (Record(*body).event["run"] for body in group.records(labels={"type": [STARTED]}))
    return [run for run in found if run not in ended]


def records_in(group: Reader, run: str) -> list[Record]:
    """Returns the whole events of a run inside a group."""
    return [whole(group, record) for record in _records(group, run)]


def new_id() -> str:
    """Returns an id of a run or of an attempt."""
    return str(uuid.uuid4())


# Каталог вне git в любом режиме установки.
def own_directory(directory: Path) -> None:
    """Makes a directory of the engine that git does not see."""
    file = directory / ".gitignore"
    if not file.is_file():
        directory.mkdir(parents=True, exist_ok=True)
        file.write_text("*\n", encoding="utf-8")


def json_value(value: Any) -> Any:
    """Returns a value the way JSON gives it back."""
    return json.loads(_sound(json.dumps(value, ensure_ascii=False)))


# Шаги до точки возврата снова не идут, поэтому их значения остаются.
def _forget_given(group: Writer, run: str, again: Collection[str] | None) -> None:
    """Forgets the values the steps that go again have given to the data, or all of them."""
    for name, found in group.values(space := f"{_GIVEN}{run}").items():
        kept = [item for item in found if again is not None and item[0] is not None and item[0] not in again]
        if kept:
            group.put(space, name, kept)
        else:
            group.remove(space, name)


def _records(group: Reader | None, run: str) -> list[Record]:
    return [Record(*body) for body in group.records(run)] if group else []


# Половину пары знаков, которую агент отрезал от текста, ни напечатать, ни записать в файл нельзя.
def _sound(text: str) -> str:
    """Returns a text any file can hold."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


@cache
def _declared() -> dict[str, Any]:
    """Returns the event types of the engine."""
    return running().declaration("engine/events.json", "module#/$defs/events")
