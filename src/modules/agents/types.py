"""Action types, extension declarations and agent extension interface of the agents module."""
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from core.api.types import ActionResult
from engine.api.types import Decision, HookEvent, HookIn, HookOut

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


class HooksCapability(TypedDict):
    events: dict[HookEvent, list[str]]           # общее событие -> события агента
    decisions: dict[HookEvent, list[Decision]]   # решения, которые агент исполняет
    userFile: str                                  # файл хуков пользователя, сюда пишет ah sync
    sessionField: str                              # поле входа хука с идентификатором сессии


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


# module.json: "capabilities": "Capabilities"
class Capabilities(TypedDict):
    plan: NotRequired[PlanCapability]
    parallel: bool                    # хуки или транскрипт отличают вызовы субагента
    hooks: HooksCapability
    dirs: DirsCapability
    formats: FormatsCapability
    cli: str                          # имя CLI режима headless
    mention: str                      # обращение в задаче или комментарии, например @name
    skillPrefix: str                  # слово вызова скилла перед его именем: / или $


# --- действия ---

class HookCall(TypedDict):
    agent: str                        # имя расширения без модуля
    event: str                        # событие агента из аргумента команды ah agents hook
    payload: dict[str, Any]           # JSON входа хука как его дал агент


class RenderHookIn(TypedDict):
    call: HookCall
    decision: HookOut


class HookReply(TypedDict):
    stdout: str                       # ответ в формате агента
    exitCode: int


class RunIn(TypedDict):
    role: str
    prompt: str                       # задание шага целиком
    attempt: str
    servers: list[str]                # серверы MCP, разрешенные роли
    permissions: list[Permission]
    model: NotRequired[str]


# шаг, агент и модель - общие поля конверта события (ADR 0009)
class Usage(TypedDict):  # вывод
    """Model usage, data of the agents/usage event."""
    inputTokens: int                  # токены входа
    outputTokens: int                 # токены выхода
    cacheTokens: NotRequired[int]     # токены кеша, если агент их сообщает
    cost: NotRequired[float]          # стоимость в USD, если агент ее сообщает


class RunOut(TypedDict):
    exitCode: int
    session: str                      # идентификатор сессии для transcript и capture-plan
    model: NotRequired[str]           # модель, движок пишет ее в конверт события usage
    usage: NotRequired[Usage]         # расход режима headless для события usage


class TranscriptIn(TypedDict):
    session: str


class ToolCall(TypedDict):
    tool: str
    input: dict[str, Any]
    exitCode: NotRequired[int]
    subagent: NotRequired[str]        # идентификатор субагента; нет - основная сессия
    time: str


class SubagentSpan(TypedDict):
    id: str                           # идентификатор субагента
    start: str                        # начало, RFC 3339
    end: NotRequired[str]             # конец; нет - субагент не завершился


class TranscriptOut(TypedDict):
    calls: list[ToolCall]
    subagents: list[SubagentSpan]
    model: NotRequired[str]           # модель сессии для конверта события usage
    usage: NotRequired[Usage]         # расход сессии для события usage; источник для режимов session и subagent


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
