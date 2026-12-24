"""Action types, extension declarations and agent extension interface of the agents module."""
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult
from engine.api.types import AgentCapabilities, HookCall, HookIn, HookReply, RenderHookIn, RunIn, RunOut, TranscriptIn, TranscriptOut

Permission = Literal["read", "search", "edit", "shell", "subagent", "network", "mcp"]   # вывод: общие имена прав


# --- объявления extension.json: capabilities ---

class PlanSession(TypedDict):
    enter: str                        # как сессия входит в режим планирования
    capture: str                      # откуда комплект забирает план: событие хука или файл


class PlanHeadless(TypedDict):
    args: list[str]                   # аргументы CLI режима планирования
    capture: str                      # откуда комплект забирает план: транскрипт или файл


class PlanCapability(TypedDict):
    session: NotRequired[PlanSession]
    headless: NotRequired[PlanHeadless]


class DirsCapability(TypedDict):
    native: str                       # родной каталог агента
    skills: str                       # каталог скиллов
    subagents: NotRequired[str]       # каталог субагентов
    rules: NotRequired[str]           # каталог правил проекта
    readsAgentsDir: bool              # читает ли агент .agents/


class FileFormat(TypedDict):
    file: str                         # имя или маска файла
    frontMatter: list[str]            # поля front matter


class FormatsCapability(TypedDict):
    rule: FileFormat                  # правило проекта
    skill: FileFormat                 # SKILL.md


# module.json: "capabilities": "Capabilities". Поля hooks и skillPrefix объявляет движок
class Capabilities(AgentCapabilities):
    plan: NotRequired[PlanCapability]
    parallel: bool                    # хуки или транскрипт отличают вызовы субагента
    dirs: DirsCapability
    formats: FormatsCapability
    cli: str                          # имя CLI режима headless
    mention: str                      # обращение в задаче или комментарии, например @name


# --- действия ---

class PermissionsIn(TypedDict):
    role: str
    allow: list[Permission]
    deny: NotRequired[list[str]]      # запреты копии PR добавляет доверенное задание


class PermissionsOut(TypedDict):
    args: list[str]                   # аргументы CLI
    files: dict[str, str]             # путь вне git -> содержимое


class CapturePlanIn(TypedDict):
    session: str


class CapturePlanOut(TypedDict):
    plan: str                         # текст плана для отчета шага plan


class CommandFinished(TypedDict):
    """Data of the agents/agent.command.finished event."""
    command: str
    exitCode: int
    subagent: NotRequired[str]


class FileRead(TypedDict):
    """Data of the agents/agent.file.read event."""
    path: str
    subagent: NotRequired[str]


class Agent(Protocol):
    """Required actions of agents.* extensions."""
    # отличает сообщение человека от сообщения другой сессии и уведомления среды и субагента от основной сессии
    def parse_hook(self, i: HookCall, /) -> ActionResult[HookIn]: ...
    def render_hook(self, i: RenderHookIn, /) -> ActionResult[HookReply]: ...
    # только в CI; переменных секретов git CLI агента не получает
    def run(self, i: RunIn, /) -> ActionResult[RunOut]: ...
    def transcript(self, i: TranscriptIn, /) -> ActionResult[TranscriptOut]: ...
    def permissions(self, i: PermissionsIn, /) -> ActionResult[PermissionsOut]: ...


# у codex нет родного режима плана
class PlanCapture(Protocol):
    """Optional action of agents.* extensions with the plan capability."""
    def capture_plan(self, i: CapturePlanIn, /) -> ActionResult[CapturePlanOut]: ...
