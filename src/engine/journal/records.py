"""Records of runs as the journal commands print and export them."""

import json
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from core.config.project import Project
from core.lib.refusal import INVALID, Refusal

from ..api.types import Event, RemoteState
from ..messages import msg
from .log import STARTED, Record, records_in
from .state import directory, opened

_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\.|$)")
_LONGEST = 80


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
        full = records_in(group, recorded.run)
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
def chosen(project: Project, remote: Sequence[RemoteState], *, run: str | None = None, take: int = 1) -> list[Recorded]:
    """Returns the runs a command asks for."""
    own, state = _started(directory(project)), directory(project)
    if run is not None:
        names = [event for event in own if event["run"] == run]
        if not names:
            raise Refusal(INVALID, msg("run_unknown", run))
    else:
        names = own[-take:]
    seen = {event["run"] for event in own}
    others = [(place, event) for place in remote for event in _started(Path(place["path"]))]
    found = []
    for event in names:
        found.append(Recorded(event["run"], "local", state))
        for place, other in others:
            if other["run"] not in seen and _same_task(event, other):
                seen.add(other["run"])
                found.append(Recorded(other["run"], place["source"], Path(place["path"])))
    return found


def data_file(name: str, version: int, suffix: str) -> str:
    """Returns the path of a version of a value."""
    return f"data/{_safe(name)}.{version}.{suffix}"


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


def _started(state: Path) -> list[Event]:
    """Returns the first events of the runs in a state directory."""
    if not state.is_dir():
        return []
    with opened(state, lambda text: None).reading() as group:
        return [Record(*body).event for body in group.records(labels={"type": [STARTED]})]


# Ключ задачи точнее ветки: в основной ветке идут запуски разных задач.
def _same_task(one: Event, other: Event) -> bool:
    if one.get("workflow") != other.get("workflow"):
        return False
    if one.get("issue") or other.get("issue"):
        return one.get("issue") == other.get("issue")
    return one.get("branch") == other.get("branch")


def _safe(name: str) -> str:
    """Returns a name any OS takes."""
    found = re.sub(r"[^\w.-]", "_", name, flags=re.ASCII)[:_LONGEST].strip(".") or "_"
    return f"_{found}" if _RESERVED.match(found) else found
