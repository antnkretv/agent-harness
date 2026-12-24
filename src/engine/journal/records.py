"""Records of runs as the journal commands print and export them."""

import json
import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple, TypeVar

from core.config.project import Project
from core.lib.refusal import INVALID, Refusal
from core.registry import code

from ..api.types import Event, RemoteState
from ..messages import msg
from .log import STARTED, Reader, Record, Warn, branch_in, whole
from .state import directory, opened

_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)")
_LONGEST = 80
_Made = TypeVar("_Made")
_RUN = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Recorded(NamedTuple):
    """Run whose events are in some state directory."""

    run: str      # id запуска
    source: str   # local или <место>:<задание>
    state: Path   # каталог состояния: свой или скачанный


class Read(NamedTuple):
    """Run read from its state directory at once."""

    records: list[Record]     # события с полными строками
    lines: list[str]          # они же, как их печатает журнал
    texts: dict[str, str]     # длинные тексты по пути в каталоге запуска


# Одни и те же строки печатает show и кладет в архив export. Вместо длинного текста - ExportedText с путем внутри каталога запуска
def lines(recorded: Recorded) -> Iterator[str]:
    """Returns the lines of events.jsonl of a run: one event a line, in the order of the journal."""
    yield from read(recorded).lines


# Имя говорит, что в тексте: outputs/<место>.<шаг>.<номер>.<поле события>.txt. Оно собрано из данных запуска, поэтому знаки, которых
# нет в именах файлов хотя бы одной ОС, заменены, выйти за каталог запуска путь не может, имена не повторяются
def texts(recorded: Recorded) -> dict[str, str]:
    """Returns long texts of a run by their path in the archive."""
    return read(recorded).texts


# Одной группой: параллельная чистка не удалит тексты между событиями и их содержанием.
def read(recorded: Recorded) -> Read:
    """Reads the events of a run with its long texts."""
    texts: dict[str, str] = {}
    printed = []
    with opened(recorded.state, lambda text: None).reading() as group:
        records = [Record(*body) for body in group.records(recorded.run)]
        for number, record in enumerate(records, 1):

            def named(path: tuple[str, ...], ref: dict[str, Any], event: Event = record.event, number: int = number) -> str:
                name = _free(texts, _place(event, number, path))
                found = group.text(ref["sha256"])
                texts[name] = ref["tail"] if found is None else found
                return name

            printed.append(json.dumps({**record.event, "data": _filed(record.event["data"], (), named)}, ensure_ascii=False))
        full = [whole(group, record) for record in records]
    # Половину суррогатной пары не напечатать и не записать в архив.
    for text in (*printed, *texts.values()):
        text.encode("utf-8")
    return Read(full, printed, texts)


def _filed(value: Any, path: tuple[str, ...], named: Any) -> Any:
    """Adds the path of the file to every reference to a long text."""
    if isinstance(value, dict):
        if value.keys() == {"sha256", "tail"}:
            return {**value, "file": named(path, value)}
        return {key: _filed(item, (*path, key), named) for key, item in value.items()}
    if isinstance(value, list):
        return [_filed(item, (*path, str(number)), named) for number, item in enumerate(value)]
    return value


# С run - этот запуск, неизвестный id - Refusal с кодом 2; иначе последние take запусков по времени начала, незаконченные тоже.
# За каждым запуском идут запуски той же задачи из remote: их каталоги состояния скачаны с других машин
def chosen(project: Project, remote: Sequence[RemoteState], *, run: str | None = None, take: int = 1,
           warn: Warn = lambda text: None) -> list[Recorded]:
    """Returns the runs a command asks for."""
    state = directory(project)
    own = _started(state, warn)
    if run is not None:
        names = [event for event in own if event["run"] == run]
        if not names:
            raise Refusal(INVALID, msg("run_unknown", run))
    else:
        names = own[-take:]
    seen = {event["run"] for event in own}
    others = [(place, *item) for place in remote for item in _foreign(place, warn)]
    found = []
    for event in names:
        found.append(Recorded(event["run"], "local", state))
        branch = _branch(state, event["run"]) if others else ""
        for place, other, there in others:
            if other["run"] not in seen and _same_task(event, branch, other, there):
                seen.add(other["run"])
                found.append(Recorded(other["run"], place["source"], Path(place["path"])))
    return found


# Чужой журнал - данные: битый или неполный команду не останавливает.
def made(runs: Iterable[Recorded], make: Callable[[Recorded], _Made], warn: Warn) -> Iterator[tuple[Recorded, _Made]]:
    """Gives runs with what is made of them and leaves out the ones of other machines that cannot be read."""
    for recorded in runs:
        try:
            found = make(recorded)
        except Exception as error:
            if recorded.source == "local":
                raise
            warn(msg("remote_run_broken", recorded.source, recorded.run, code.failure(error)))
            continue
        yield recorded, found


def data_file(name: str, version: int, suffix: str) -> str:
    """Returns the path of a version of a value."""
    return f"data/{_safe(name)}.{_safe(str(version))}.{suffix}"


# Регистр букв различают не все ОС.
def _free(taken: dict[str, str], name: str) -> str:
    """Returns a name no other text has."""
    known = {item.lower() for item in taken}
    stem, _, suffix = name.rpartition(".")
    found, number = name, 1
    while found.lower() in known:
        number += 1
        found = f"{stem}-{number}.{suffix}"
    return found


def _place(event: Event, number: int, path: tuple[str, ...]) -> str:
    """Returns the path of a long text."""
    if event["type"] == STARTED and path[0] == "snapshot":
        return "/".join(("workflow", *(_safe(part) for part in path[1].split("/"))))
    if path[0] in ("files", "data") and len(path) == 2 and (event["type"] == STARTED or "versions" in event["data"]):
        return data_file(path[1], event["data"].get("versions", {}).get(path[1], 1), "md")
    parts = (event.get("stage", "run"), *([event["step"]] if "step" in event else []), str(number), ".".join(path))
    return f"outputs/{'.'.join(_safe(part) for part in parts)}.txt"


def _started(state: Path, warn: Warn) -> list[Event]:
    """Returns the first events of the runs in a state directory."""
    if not state.is_dir():
        return []
    with opened(state, warn).reading() as group:
        return [Record(*body).event for body in group.records(labels={"type": [STARTED]})]


# Id чужого запуска становится каталогом архива.
def _foreign(place: RemoteState, warn: Warn) -> list[tuple[Event, str]]:
    """Returns the first events of the runs of another machine with their branches."""
    state, found = Path(place["path"]), []

    def add(body: Any, group: Reader) -> None:
        event = Record(*body).event
        if _RUN.fullmatch(str(event.get("run"))):
            found.append((event, "" if event.get("issue") else branch_in(group, event["run"])))
        else:
            warn(msg("remote_run_wrong", place["source"], ascii(event.get("run"))))

    if not state.is_dir():
        return []
    try:
        with opened(state, warn).reading() as group:
            for body in group.records(labels={"type": [STARTED]}):
                try:
                    add(body, group)
                except Exception as error:
                    warn(f"{place['source']}: {code.failure(error)}")
    except Refusal as refusal:
        warn(f"{place['source']}: {refusal}")
    except Exception as error:
        warn(f"{place['source']}: {code.failure(error)}")
    return found


# Ветку создает и сам запуск, поэтому его ветка - у последнего события.
def _branch(state: Path, run: str) -> str:
    """Returns the branch of a run."""
    with opened(state, lambda text: None).reading() as group:
        return branch_in(group, run)


# Ключ задачи точнее ветки: в основной ветке идут запуски разных задач.
def _same_task(one: Event, branch: str, other: Event, there: str) -> bool:
    if one.get("workflow") != other.get("workflow"):
        return False
    if one.get("issue") or other.get("issue"):
        return one.get("issue") == other.get("issue")
    return branch == there


def _safe(name: str) -> str:
    """Returns a name any OS takes."""
    found = re.sub(r"[^\w.-]", "_", name, flags=re.ASCII)[:_LONGEST].strip(".") or "_"
    return f"_{found}" if _RESERVED.match(found) else found
