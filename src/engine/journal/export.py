"""Archive with runs that is read without the kit."""

import json
import os
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict, cast
from zipfile import ZIP_DEFLATED, ZipFile

from core.api.types import Sourced
from core.config.project import Project

from ..api.types import ArtifactKind, CommandSource, Event, HumanReply, InputsSource, RunState, System
from ..run.state import Run
from .log import ENDED, STARTED, Record, Warn, own_directory
from .records import Recorded, data_file, made, read
from .state import exports

FORMAT = 1
"""Version of the files inside the archive."""


class Performer(TypedDict):
    """Agent and its model, as events name them."""

    agent: str
    model: NotRequired[str]


class DataVersion(TypedDict):
    """Version of a value of the run."""

    time: str                  # когда этап кончился или начался запуск
    stage: NotRequired[str]    # место; нет - значение дал вход запуска
    file: NotRequired[str]     # data/<имя>.<номер>.md, у составного значения .json, у требований requirements/<номер>.json;
                               # нет - значения больше нет


class Artifact(TypedDict):
    """What a step gave outside of the run, as its action tells it."""

    kind: ArtifactKind
    time: str                  # конец шага
    stage: str                 # место
    step: str                  # шаг
    input: dict[str, Any]      # вход действия, например ветка и база PR
    output: dict[str, Any]     # выход действия: ключ, ссылка, номер, sha, вердикт


class Reply(TypedDict):
    """Answer of a human."""

    time: str
    stage: str                 # место, которое ждало ответа
    reply: HumanReply


class Command(TypedDict):
    """Command that moved a stopped run or cancelled it."""

    time: str
    command: Literal["resume", "skip", "cancel"]
    source: CommandSource
    session: NotRequired[str]  # сессия, чья оболочка подала команду; нет при shell - автор неизвестен


# Собран из событий запуска: своего источника у файла нет
class ExportedRun(TypedDict):
    """run.json of a run."""

    format: int                                        # FORMAT
    run: str                                           # id запуска
    source: str                                        # local или <место>:<задание>
    kit: list[str]                                     # версии комплекта: начал запуск и продолжали его
    workflow: str
    version: int                                       # version из workflow.yaml
    state: RunState                                    # итог или состояние незаконченного запуска
    reason: NotRequired[str]                           # причина падения, остановки или отмены
    started: str                                       # начало
    finished: NotRequired[str]                         # конец; нет - запуск не закончен
    system: System
    performers: list[Performer]                        # кто вел шаги
    sessions: list[str]                                # сессии агента, привязанные к запуску
    starter: NotRequired[str]                          # сессия, которая начала дочерний запуск; нет - не дочерний или она неизвестна
    branch: NotRequired[str]                           # ветка задачи
    task: NotRequired[dict[str, Any]]                  # задача: входы с task: true, у которых есть значение
    stage: NotRequired[str]                            # место из --stage
    skip: NotRequired[list[str]]                       # пропущенные места
    inputs: dict[str, Any]                             # действующие, вместе с sources и skip; прежние - в events.jsonl
    sources: dict[str, InputsSource]
    config: dict[str, Sourced]                         # действующий конфиг без секретов
    output: NotRequired[dict[str, Any]]                # outputs workflow
    data: dict[str, list[DataVersion]]                 # данные этапов по версиям
    requirements: list[DataVersion]                    # список требований после каждого изменения
    artifacts: list[Artifact]                          # задача, PR, коммиты, отзывы, мерж
    replies: list[Reply]
    commands: list[Command]                            # кто продолжал, пропускал и отменял


# В архиве каталог <id>/ на запуск: run.json, events.jsonl, data/, requirements/, outputs/, workflow/ - снимок файлов, по которым он шел.
# Имя архива - <id>.zip, для нескольких выбранных запусков - <число>-runs-<дата и время>.zip; запуски с других машин имя не меняют.
# Архив сначала пишется рядом и заменяет прежний целиком: обрыв не оставляет половины. Хранилище читает одной группой
def pack(project: Project, runs: Sequence[Recorded], warn: Warn = lambda text: None) -> Path:
    """Writes the archive with runs into the export directory and returns its path."""
    own = [recorded.run for recorded in runs if recorded.source == "local"]
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    directory = exports(project)
    own_directory(directory)
    archive = directory / (f"{own[0]}.zip" if len(own) == 1 else f"{len(own)}-runs-{stamp}.zip")
    draft = archive.with_name(f"{archive.name}.{os.getpid()}.tmp")
    try:
        with ZipFile(draft, "w", ZIP_DEFLATED) as packed:
            for recorded, files in made(runs, _files, warn):
                for name, text in files.items():
                    packed.writestr(f"{recorded.run}/{name}", text)
        draft.replace(archive)
    finally:
        draft.unlink(missing_ok=True)
    return archive


def _files(recorded: Recorded) -> dict[str, str]:
    """Returns the files of a run by their path."""
    found = read(recorded)
    files = dict(found.texts)
    about = _about(recorded, found.records, files)
    return {"run.json": _json(about), "events.jsonl": "".join(f"{line}\n" for line in found.lines), **files}


def _about(recorded: Recorded, records: Sequence[Record], files: dict[str, str]) -> ExportedRun:
    """Returns run.json and adds the files it names."""
    run = Run(recorded.run)
    requirements: list[DataVersion] = []
    data: dict[str, list[DataVersion]] = {}
    for record in records:
        event, before = record.event, run.requirements
        run.apply([record])
        if run.requirements != before:
            name = f"requirements/{len(requirements) + 1}.json"
            files[name] = _json(run.requirements)
            requirements.append(_version(event, name))
        for name, version, value, suffix in _versions(event, files):
            path = data_file(name, version, suffix)
            if value is not None:
                files[path] = value
            data.setdefault(name, []).append(_version(event, path if value is not None else None))
    events = [record.event for record in records]
    started = events[0]
    first = started["data"]
    about: ExportedRun = {
        "format": FORMAT, "run": run.id, "source": started["source"] if recorded.source == "local" else recorded.source,
        "kit": list(dict.fromkeys(event["data"]["kit"] for event in events if "kit" in event["data"])),
        "workflow": first["workflow"], "version": first["version"], "state": run.status, "started": started["time"],
        "system": first["system"], "performers": _performers(events), "sessions": list(run.sessions),
        "inputs": run.inputs, "sources": run.sources, "config": first["config"], "data": data, "requirements": requirements,
        "artifacts": _artifacts(events), "commands": _commands(events),
        "replies": [Reply(time=event["time"], stage=event["stage"], reply=cast(HumanReply, event["data"]))
                    for event in events if event["type"] == "engine/human.reply"]}
    if run.ended:
        last = next(event for event in reversed(events) if event["type"] in ENDED)   # после конца пишут хуки
        about["finished"] = last["time"]
        if "output" in last["data"]:
            about["output"] = last["data"]["output"]
    if run.reason:
        about["reason"] = run.reason
    if run.starter:
        about["starter"] = run.starter
    if run.branch:
        about["branch"] = run.branch
    if run.task:
        about["task"] = run.task
    if run.stage:
        about["stage"] = run.stage
    if run.skip:
        about["skip"] = list(run.skip)
    return about


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _version(event: Event, file: str | None) -> DataVersion:
    found: DataVersion = {"time": event["time"]}
    if "stage" in event:
        found["stage"] = event["stage"]
    if file is not None:
        found["file"] = file
    return found


# У данных с file: true текст файла лежит рядом со значением.
def _versions(event: Event, files: Mapping[str, str]) -> Iterator[tuple[str, int, str | None, str]]:
    """Returns the values an event gives: name, version, text and suffix of the file."""
    data = event["data"]
    if event["type"] != STARTED and "versions" not in data:
        return
    for name, value in data.get("data", {}).items():
        version = data.get("versions", {}).get(name, 1)
        kept = files.get(data_file(name, version, "md")) if name in data.get("files", {}) else None
        text = kept if kept is not None else value if isinstance(value, str) or value is None else _json(value)
        yield name, version, text, "md" if isinstance(text, str) and (kept is not None or isinstance(value, str)) else "json"


def _performers(events: Sequence[Event]) -> list[Performer]:
    found: list[Performer] = []
    for event in events:
        if "agent" in event:
            performer: Performer = {"agent": event["agent"]}
            if "model" in event:
                performer["model"] = event["model"]
            if performer not in found:
                found.append(performer)
    return found


def _artifacts(events: Sequence[Event]) -> list[Artifact]:
    found: list[Artifact] = []
    given: dict[str, Any] = {}
    for event in events:
        if event["type"] == "engine/step.started":
            given = event["data"].get("input", {})
        if event["type"] == "engine/step.finished" and "artifact" in event["data"]:
            asked = given.get("input", {}) if event["data"].get("output") is not None and "action" in given else given
            found.append({"kind": event["data"]["artifact"], "time": event["time"], "stage": event["stage"], "step": event["step"],
                          "input": asked, "output": event["data"]["output"]})
    return found


# Сессию называет событие, которое идет следом за командой.
def _commands(events: Sequence[Event]) -> list[Command]:
    found: list[Command] = []
    for event in events:
        data = event["data"]
        if event["type"] == "engine/run.unblocked":
            found.append({"time": event["time"], "command": data["command"], "source": data["source"]})
        elif event["type"] == "engine/run.cancelled":
            found.append({"time": event["time"], "command": "cancel", "source": data["source"]})
        elif event["type"] == "engine/session.called" and found and found[-1]["command"] == data["command"]:
            found[-1]["session"] = data["session"]
    return found
