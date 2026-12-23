"""Archive with runs that is read without the kit."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict

from core.api.types import Sourced
from core.config.project import Project

from ..api.types import ArtifactKind, CommandSource, HumanReply, InputsSource, RunState, System
from .records import Recorded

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
    issue: NotRequired[str]                            # ключ задачи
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
def pack(project: Project, runs: Sequence[Recorded]) -> Path:
    """Writes the archive with runs into the export directory and returns its path."""
    raise NotImplementedError
