"""Shared types of core.api."""

from typing import Any, Generic, Literal, NotRequired, Protocol, TypeAlias, TypedDict, TypeVar

# --- statuses and modes ---

Severity = Literal["blocker", "major", "minor", "info"]
"""Finding severity."""

# failure - проверяемое не прошло, error - выполнить нельзя, pending - результат позже
StepStatus = Literal["success", "failure", "error", "pending"]
"""Status of a step or action."""

# из blocked выводят только ah workflow resume, ah workflow skip и ah workflow cancel
RunState = Literal["running", "waiting", "blocked", "succeeded", "failed", "cancelled"]
"""Run state."""

# headless - только в CI
RoleMode = Literal["session", "subagent", "headless"]
"""Role mode."""

# local - .ah/ в .git/info/exclude, project - .ah/ в git
InstallMode = Literal["local", "project"]
"""Installation mode."""


# out: "Empty" и in: "Empty" в module.json
class Empty(TypedDict):
    """Empty action input or output."""


# хвост в событии, полный текст в таблице длинных текстов журнала
class TextRef(TypedDict):
    """Reference to a long text."""

    sha256: str  # хеш полного текста
    tail: str    # хвост


# --- findings ---

# Находка: объект result SARIF 2.1.0, вывод инструмента в SARIF принимается без преобразования.

class Region(TypedDict, total=False):
    startLine: int    # строка
    startColumn: int  # колонка
    endLine: int      # последняя строка


class ArtifactLocation(TypedDict):
    uri: str  # путь от корня репозитория


class PhysicalLocation(TypedDict):
    artifactLocation: ArtifactLocation  # файл
    region: NotRequired[Region]         # место в файле


class Location(TypedDict):
    physicalLocation: PhysicalLocation  # файл и место


class Message(TypedDict):
    text: str  # сообщение на английском


class FindingProperties(TypedDict, total=False):
    severity: Severity  # уровень комплекта
    fix: str            # команда исправления, ее печатает ah doctor  # вывод: имя поля


class Finding(TypedDict):
    """Finding of a gate, acceptance check or doctor check."""

    ruleId: str                                                           # id гейта или проверки <владелец>/<имя>
    message: Message                                                      # что не так
    level: NotRequired[Literal["none", "note", "warning", "error"]]       # уровень SARIF
    locations: NotRequired[list[Location]]                                # файл и строка
    baselineState: NotRequired[Literal["new", "unchanged", "updated", "absent"]]  # unchanged - "было до задачи"
    properties: NotRequired[FindingProperties]                            # поля комплекта
    # вывод: без properties.severity уровень берется из level: error - blocker, warning - major, note - minor, none - info


# --- requirements and step report ---

# Свидетельство: факт из диффа, журнала или текста задачи; вариант задает kind, как в step-report.schema.json.

class PathEvidence(TypedDict):
    kind: Literal["file", "read"]  # файл в диффе или чтение файла
    path: str                      # файл


class CommandEvidence(TypedDict):
    kind: Literal["command"]       # команда в журнале
    command: str                   # команда
    exitCode: int                  # код выхода команды


class QuoteEvidence(TypedDict):
    kind: Literal["quote"]         # цитата задачи
    quote: str                     # дословная цитата


Evidence: TypeAlias = PathEvidence | CommandEvidence | QuoteEvidence
"""Fact from the diff, the journal or the task text."""


# список строит шаг plan, ядро ведет его по событиям запуска
class Requirement(TypedDict):
    """Task requirement."""

    id: int                                                    # номер
    text: str                                                  # формулировка
    quote: str                                                 # дословная цитата задачи, при source acceptance - ответа человека
    status: Literal["open", "done", "deferred", "dropped"]     # deferred и dropped ставит только человек
    steps: NotRequired[list[str]]                              # область: шаги, которые по нему отчитываются  # вывод
    source: NotRequired[Literal["task", "acceptance"]]         # acceptance - цитата из ответа человека на приемке; пусто - task


class Proposal(TypedDict):
    action: Literal["defer", "drop"]  # что агент предлагает человеку
    reason: str                       # почему


class RequirementReport(TypedDict):
    id: int                                        # номер требования
    status: Literal["done", "partial", "none"]     # вывод: значения статуса
    evidence: list[Evidence]                       # свидетельства
    propose: NotRequired[Proposal]                 # предложение отложить или снять


class Quote(TypedDict):
    path: str   # файл на базовой ветке или contract:<workflow>/<шаг>
    quote: str  # дословная цитата


class Conflict(TypedDict):
    rule: Quote   # правило проекта, которое действует
    other: Quote  # противоположная сторона


# поля - переменные шаблонов commit-title и commit-message модуля git; вход git.commit и git.squash
class CommitFields(TypedDict):
    """Commit fields of an agent step report."""

    type: str                         # значение из настройки git commit-types
    scope: NotRequired[str]           # пусто - без скобок
    breaking: NotRequired[bool]       # знак ! в заголовке
    summary: str                      # описание заголовка
    body: NotRequired[str]            # тело, предел слов - настройка git commitBodyWords


# схема - core/schemas/step-report.schema.json
class StepReport(TypedDict):
    """Report of an agent step."""

    attempt: str                                       # попытка из задания
    requirements: NotRequired[list[RequirementReport]] # отчет по требованиям в области шага
    conflicts: NotRequired[list[Conflict]]             # новые расхождения правил проекта
    commit: NotRequired[CommitFields]                  # поля коммита шага, который правит файлы
    data: NotRequired[dict[str, Any]]                  # поля формы шага из контракта workflow


# --- gates ---

GateFormat = Literal["exit-code", "lines", "pattern", "sarif", "junit"]
"""Gate output format."""


# Итог гейта; он же данные события core/gate.finished.

class _GateBase(TypedDict):
    gate: str                        # id гейта
    output: NotRequired[TextRef]     # вывод инструмента; ставит ядро при записи в журнал


class GatePassed(_GateBase):
    status: Literal["success"]


class GateFailed(_GateBase):
    status: Literal["failure"]       # находки
    findings: list[Finding]


class GateErrored(_GateBase):
    status: Literal["error"]         # гейт не запустился (коды 126, 127)
    cause: str                       # причина: нет инструмента, сети, доступа


GateResult: TypeAlias = GatePassed | GateFailed | GateErrored
"""Result of one gate."""


class _GateInputBase(TypedDict):
    gate: str                        # id гейта
    files: list[str]                 # измененные файлы в охвате
    base: str                        # коммит базы диффа
    params: dict[str, Any]           # параметры гейта


class AdHocGateInput(_GateInputBase):
    """Gate input outside an acceptance step: ah gate, ah cicd check, the ready step."""


class StepGateInput(_GateInputBase):
    """Gate input on an acceptance step."""

    step: str                                     # шаг приемки
    report: StepReport                            # принятый отчет шага
    requirements: list[Requirement]               # требования запуска
    source: NotRequired[Literal["hooks", "tool.after", "transcript"]]  # откуда события работы шага: хуки requires или сверка fallback


GateInput: TypeAlias = AdHocGateInput | StepGateInput
"""Input of a gate written in Python."""


# файл гейта из run экспортирует функцию gate с этой сигнатурой
class Gate(Protocol):
    """Gate written in Python."""

    def __call__(self, input: GateInput) -> GateResult: ...


# --- config ---

# умолчание владельца, .ah/config.yaml, файл машины, .ah/config.local.yaml, переменная окружения
ValueSource = Literal["default", "project", "machine", "local", "env"]
"""Source of a config value."""


class Sourced(TypedDict):
    value: Any                 # значение; у секрета в ah show config не печатается
    source: ValueSource        # источник
    file: NotRequired[str]     # файл слоя


# предок исключений core.api; комментарий над функцией называет ее исключения
class ApiError(Exception):
    """Refusal of a core API call."""


# конфиг не проходит схему или слой задает то, что можно только в проекте; код выхода 2
class ConfigError(ApiError):
    """Invalid configuration."""


# секрета нет ни в окружении, ни в разделе secrets файла машины; отказ с подсказкой ah config set
class SecretMissing(ApiError):
    """Required secret is not set."""


# тип события не объявлен или data не проходит схему типа
class EventError(ApiError):
    """Event outside its declaration."""


# шаблона <владелец>/<имя> нет ни у одного владельца
class TemplateMissing(ApiError):
    """Template not found."""


# текущий запуск - незаконченный запуск задачи рабочей копии процесса; его нет
class NoRun(ApiError):
    """No current run."""


# --- context ---

# файл читается из базовой ветки
class RuleRef(TypedDict):
    """Project rule from the registry."""

    id: str                                 # id записи реестра
    path: str                               # файл правила
    why: Literal["all", "paths"]            # маска на все дерево или пересечение с путями задачи


class DocRef(TypedDict):
    id: str    # id записи knowledge
    path: str  # документ по ссылке, агент открывает его сам


class OverrideRef(TypedDict):
    id: str    # id переопределения
    text: str  # дописка к промпту шага или проверяющего


class StepContext(TypedDict):
    run: str                              # id запуска
    workflow: str                         # workflow
    step: str                             # шаг
    attempt: str                          # попытка
    role: str                             # роль
    mode: RoleMode                        # режим роли
    inputs: dict[str, Any]                # входные параметры
    base: str                             # базовая ветка
    branch: str                           # ветка задачи
    workdir: str                          # основной клон или tree/
    session: NotRequired[str]             # сессия агента, привязанная к запуску
    taskDir: str                          # .ah/worktrees/<ветка>/
    paths: list[str]                      # пути задачи: до implement - из отчета plan, после - из диффа
    prompts: list[str]                    # файлы текста шага: общая часть, контракт, процедура, проверяющие
    rules: list[RuleRef]                  # правила проекта по маскам и роли
    knowledge: NotRequired[list[DocRef]]  # документы раздела knowledge реестра по ссылке
    overrides: list[OverrideRef]          # переопределения этого шага
    requirements: list[Requirement]       # требования в области шага
    skill: NotRequired[str]               # скилл проекта из --skill
    language: NotRequired[str]            # язык, на котором агент пишет людям


# --- expression data ${{ ... }} in workflow.yaml ---

class StepData(TypedDict):
    outcome: StepStatus                   # статус шага
    output: Any                           # выход действия, принятый отчет агента, у шага wait - данные события, у uses: workflow - outputs вложенного, без них - выход его последнего шага
    cause: NotRequired[str]               # причина failure или error, для цепочек onFailure  # вывод


# в if шага wait .last.output - данные события-кандидата  # вывод
class LastData(StepData):
    step: str                             # id прошлого шага


# вывод: у вложенного workflow .workflow - он сам
class WorkflowData(TypedDict):
    """Workflow that runs the step."""

    name: str                             # имя workflow
    settings: dict[str, Any]              # .workflow.settings.<имя>: settings из workflow.yaml поверх них workflows.<имя>.settings конфига


class RunData(TypedDict):
    id: str                               # id запуска
    ci: bool                              # вывод: .run.ci - запуск через core.api.workflows.start(ci=True) модулем CI; все роли в режиме headless (ADR 0008)
    deferred: list[int]                   # вывод: номера требований, которые человек отложил ah workflow requirement defer; производное от requirements для выражений без фильтра списка
    requirements: list[Requirement]       # текущие требования запуска, с уточнениями приемки
    change: NotRequired[int]              # вывод: .run.change - номер PR: в CI из workflows.start(change=...), в сессии - открытый PR ветки рабочей копии задачи


class ExprContext(TypedDict):
    """Root of a workflow.yaml expression."""

    inputs: dict[str, Any]                # входные параметры запуска
    steps: dict[str, StepData]            # прошедшие шаги по id
    last: LastData                        # прошлый шаг
    settings: dict[str, Any]              # действующий конфиг: разделы модулей и ядра, например .settings.git.base
    workflow: WorkflowData                # вывод: настройки workflow только здесь, а не в .settings.<workflow>
    run: RunData                          # вывод: признаки запуска


# --- journal ---

# схема конверта - core/schemas/event.schema.json
class Event(TypedDict):
    """Journal event."""

    time: str                    # ISO 8601 UTC
    run: str                     # id запуска
    type: str                    # <владелец>/<имя>
    version: int                 # версия типа
    source: str                  # local или ci:<задание>
    data: dict[str, Any]         # данные по схеме типа
    workflow: NotRequired[str]   # вложенный workflow
    step: NotRequired[str]       # шаг
    agent: NotRequired[str]      # агент
    model: NotRequired[str]      # модель


# Данные событий ядра, типы - core/events.json.

# сообщение человека, строка triggers, умолчание конфига, аргумент ah workflow run из оболочки;
# агент по контракту передает только --issue, хуки текст команд не разбирают
InputsSource = Literal["message", "triggers", "config", "shell"]  # вывод: значения
"""Source of an input parameter."""


class RunStarted(TypedDict):
    workflow: str                       # workflow
    issue: NotRequired[str]             # задача трекера
    inputs: dict[str, Any]              # входные параметры
    sources: dict[str, InputsSource]    # источник каждого параметра


class SessionBound(TypedDict):
    session: str  # идентификатор сессии агента


class RunResumed(TypedDict):
    by: Literal["run", "next", "report", "resume"]  # вызов, который продолжил запуск


class RunBlocked(TypedDict):
    cause: Literal["maxIterations", "sameFinding", "error", "stopContinues", "sameDenial"]  # какой лимит сработал
    reason: str   # причина на английском
    resume: str   # команда продолжения


class RunUnblocked(TypedDict):
    command: Literal["resume", "skip"]  # команда человека


# итог задает сам тип события
class RunFinished(TypedDict):
    """Data of core/run.finished."""


class RunFailed(TypedDict):
    reason: str  # причина


class RunCancelled(TypedDict):
    reason: NotRequired[str]  # причина от человека


class StepStarted(TypedDict):
    uses: str        # действие
    iteration: int   # номер захода на шаг


# статус success задает сам тип события
class StepFinished(TypedDict):
    output: NotRequired[dict[str, Any]]      # выход действия


class StepFailedFailure(TypedDict):
    status: Literal["failure"]   # проверяемое не прошло
    findings: list[Finding]      # находки


class StepFailedError(TypedDict):
    status: Literal["error"]     # выполнить нельзя
    cause: str                   # причина


StepFailed: TypeAlias = StepFailedFailure | StepFailedError
"""Data of core/step.failed."""


class StepRetried(TypedDict):
    retry: int   # номер повтора
    cause: str   # причина error


class StepWaiting(TypedDict):
    attempt: NotRequired[str]  # задание агенту
    event: NotRequired[str]    # тип события шага wait


# пропускает только человек командой ah workflow skip
class StepSkipped(TypedDict):
    reason: str               # причина от человека


# Сообщение человека, пока запуск ждет core/human.reply, или ah workflow accept.

class HumanAccepted(TypedDict):
    accepted: Literal[True]               # ah workflow accept без --changes
    source: Literal["shell"]              # ah workflow accept из оболочки


class HumanChanges(TypedDict):
    accepted: Literal[False]
    text: str                             # находки человека
    source: Literal["message", "shell"]   # сообщение в сессии или ah workflow accept --changes


HumanReply: TypeAlias = HumanAccepted | HumanChanges
"""Data of core/human.reply."""


class StepBranched(TypedDict):
    to: str                                       # следующий шаг
    via: Literal["onFailure", "switch", "next"]   # какой переход


GateFinished: TypeAlias = GateResult
"""Data of core/gate.finished."""


class GateSkipped(TypedDict):
    gate: str                                     # id гейта
    step: str                                     # шаг приемки
    agent: str                                    # агент шага
    missing: list[str]                            # события requires, которых у агента нет
    reason: str                                   # нечем сверить по fallback


class HookDenied(TypedDict):
    event: str    # общее событие хука
    rule: str     # правило <владелец>/<имя>
    reason: str   # причина


class HookRewritten(TypedDict):
    event: str  # общее событие хука
    rule: str   # правило


class HookContinued(TypedDict):
    count: int  # решений continue подряд


class AgentTaskAssigned(TypedDict):
    attempt: str     # попытка
    role: str        # роль
    mode: RoleMode   # режим роли
    prompt: str      # контракт шага <владелец>/<имя>


class AgentReportAccepted(TypedDict):
    attempt: str  # попытка


class AgentReportRejected(TypedDict):
    gate: str                 # гейт приемки
    message: str              # что не так
    attempt: NotRequired[str] # попытка


class AgentSubagent(TypedDict):
    attempt: str   # попытка шага
    subagent: str  # идентификатор субагента


# --- hooks ---

# Расширение agents.* переводит формат агента в эти типы.
# Правила хуков действуют только внутри запуска: вне его ah hook завершается с кодом 0 и пустым выводом.
# Исключение - вход в запуск: run-inputs разбирает сообщение со скиллом запуска до ah workflow run, session-bind
# привязывает сессию ее первым tool.after после core/run.started или core/run.resumed от ah workflow run.

HookEvent = Literal[
    "session.start", "session.end", "prompt.submit", "tool.before", "tool.after",
    "file.read", "stop", "subagent.start", "subagent.stop", "compact.before",
]

# allow; deny с причиной; rewrite - заменить вход инструмента; context - добавить текст; continue - не дать сессии завершиться
Decision = Literal["allow", "deny", "rewrite", "context", "continue"]
"""Decision of a hook rule."""


# Общее событие хука; поля задает event. subagent у tool.* и file.read - вызов субагента, нет - основная сессия.

class _HookInBase(TypedDict):
    agent: str                             # расширение агента
    session: str                           # идентификатор сессии, у Cursor conversation_id


class SessionHookIn(_HookInBase):
    event: Literal["session.start", "session.end", "stop", "compact.before"]


class PromptHookIn(_HookInBase):
    event: Literal["prompt.submit"]
    prompt: str                            # сообщение
    human: bool                            # сообщение от человека, а не уведомление среды


class ToolBeforeHookIn(_HookInBase):
    event: Literal["tool.before"]
    tool: str                              # инструмент
    input: dict[str, Any]                  # вход инструмента
    subagent: NotRequired[str]             # идентификатор субагента


class ToolAfterHookIn(_HookInBase):
    event: Literal["tool.after"]
    tool: str                              # инструмент
    input: dict[str, Any]                  # вход инструмента
    exitCode: NotRequired[int]             # код выхода, только у команды оболочки
    subagent: NotRequired[str]             # идентификатор субагента


class FileReadHookIn(_HookInBase):
    event: Literal["file.read"]
    path: str                              # прочитанный файл
    subagent: NotRequired[str]             # идентификатор субагента


class SubagentHookIn(_HookInBase):
    event: Literal["subagent.start", "subagent.stop"]
    subagent: str                          # идентификатор субагента


HookIn: TypeAlias = SessionHookIn | PromptHookIn | ToolBeforeHookIn | ToolAfterHookIn | FileReadHookIn | SubagentHookIn
"""Common hook event."""


# Решение правила хука; поля задает decision.

class HookAllow(TypedDict):
    decision: Literal["allow"]


class HookDeny(TypedDict):
    decision: Literal["deny"]
    reason: str                             # причина


class HookRewrite(TypedDict):
    decision: Literal["rewrite"]
    input: dict[str, Any]                   # новый вход инструмента


class HookContext(TypedDict):
    decision: Literal["context"]
    context: str                            # текст, который получает агент


class HookContinue(TypedDict):
    decision: Literal["continue"]
    message: str                            # задание шага


HookOut: TypeAlias = HookAllow | HookDeny | HookRewrite | HookContext | HookContinue
"""Hook rule decision."""


class RunView(TypedDict):
    """Run bound to the session."""

    run: str                       # id запуска
    state: RunState                # состояние
    step: str                      # текущий шаг
    attempt: NotRequired[str]      # попытка шага агента
    inputs: dict[str, Any]         # входные параметры


# None - правило молчит, итоговое решение сводит диспетчер ядра.
# Отказ только по структурным полям события - prompt, session, subagent, путь файла;
# текст команды оболочки в input правило не разбирает. Файл правила и его функция rule - spec/CONVENTIONS.md.
class HookRule(Protocol):
    """Hook rule of an owner."""

    def __call__(self, event: HookIn, run: RunView | None) -> HookOut | None: ...  # None - только у run-inputs и session-bind


# --- process ---

class ProcessResult(TypedDict):
    exitCode: int     # код выхода; 126 и 127 - инструмент не запустился
    output: TextRef   # stdout и stderr: хвост и ссылка на полный текст в журнале
    timedOut: bool    # группа завершена по таймауту


# --- protocol ---

# Встроенное расширение получает вход и выход действий объектами, свое расширение с кодом -
# JSON: ActionRequest через stdin, ActionResult через stdout.

class _ActionContextBase(TypedDict):
    root: str                           # корень репозитория
    workdir: str                        # рабочая копия: основной клон или tree/ задачи
    mode: InstallMode                   # режим установки
    source: str                         # local или ci:<задание>
    settings: dict[str, Any]            # действующие настройки владельца действия, секреты только его


# ah init, ah sync, ah workflow log, подписчик notify, сервер окружения
class OutOfRunContext(_ActionContextBase):
    """Context of an action called outside a run."""


class InRunContext(_ActionContextBase):
    """Context of an action called by a run step."""

    run: str                            # id запуска
    workflow: str                       # workflow запуска
    step: str                           # шаг
    inputs: dict[str, Any]              # входные параметры запуска
    attempt: NotRequired[str]           # попытка шага агента
    agent: NotRequired[str]             # агент, который ведет шаг


ActionContext: TypeAlias = OutOfRunContext | InRunContext
"""Context of an action call."""


class ActionRequest(TypedDict):
    """Input envelope of a custom code extension."""

    protocol: int             # версия протокола
    action: str               # имя действия контракта
    context: ActionContext    # контекст вызова
    input: dict[str, Any]     # вход по типу in действия


class EmittedEvent(TypedDict):
    type: str             # объявленный тип <владелец>/<имя>
    data: dict[str, Any]  # данные по схеме типа


# Конверт выхода действия; поля задает status. T - тип out действия из module.json, у out: "Empty" - Empty.

T = TypeVar("T")


class ActionSuccess(TypedDict, Generic[T]):
    status: Literal["success"]
    data: T                                     # выход по типу out действия
    events: NotRequired[list[EmittedEvent]]     # события, которые ядро пишет в журнал


class ActionFailure(TypedDict):
    status: Literal["failure"]
    findings: list[Finding]                     # находки
    events: NotRequired[list[EmittedEvent]]     # события, которые ядро пишет в журнал


class ActionError(TypedDict):
    status: Literal["error"]
    cause: str                                  # причина; агент ее не получает


class ActionPending(TypedDict):
    status: Literal["pending"]
    events: NotRequired[list[EmittedEvent]]     # события, которые ядро пишет в журнал


ActionResult: TypeAlias = ActionSuccess[T] | ActionFailure | ActionError | ActionPending
"""Output envelope of an action."""


# detect: есть ли продукт. У методологии - действие, у остальных - условие в extension.json.

class DetectIn(TypedDict):
    agent: str | None                                   # агент, который ведет шаг
    procedure: NotRequired[Literal["plan", "implement"]]  # процедура, ради которой спрашивают  # вывод


class DetectOut(TypedDict):
    present: bool  # продукт есть
    reason: str    # причина, ah workflow run печатает ее при отказе


# init: вопросы, файлы и находки для ah init.

class Question(TypedDict):
    id: str                        # ключ без префикса, так он лежит в InitIn.answers; в ah init --answer - <модуль>.<id>
    text: str                      # вопрос человеку
    options: NotRequired[list[str]]  # варианты
    default: NotRequired[str]      # умолчание владельца
    recommended: NotRequired[str]  # рекомендация


class FileWrite(TypedDict):
    path: str     # путь от корня проекта
    content: str  # содержимое


class InitIn(TypedDict):
    mode: InstallMode             # выбранный режим установки
    answers: dict[str, str]       # ответы на вопросы прошлого вызова
    detected: dict[str, Any]      # что ядро уже узнало: origin, выбранные расширения


class InitOut(TypedDict):
    questions: list[Question]     # вопросы без ответа; ядро зовет init снова с ответами  # вывод: порядок вызовов
    files: list[FileWrite]        # файлы, которые пишет ah init
    findings: list[Finding]       # находки, например готовый шаг ah cicd check для CI проекта
    config: dict[str, Any]        # отличия от умолчаний для раздела модуля в конфиге


# sync: файлы и записи вне .ah/ по ah sync. Список записанного ядро хранит в базе машины.

# Записанное: расхождение хеша называет ah doctor.

class SyncFile(TypedDict):
    path: str                         # свой файл
    kind: Literal["file"]
    sha256: str                       # хеш записанного


class SyncEntry(TypedDict):
    path: str                         # чужой файл, например хуки пользователя
    kind: Literal["entry"]
    key: str                          # ключ записи в чужом файле
    sha256: str                       # хеш записанного


SyncRecord: TypeAlias = SyncFile | SyncEntry
"""What ah sync wrote."""


class SyncIn(TypedDict):
    remove: bool                  # ah sync --remove: убрать записанное
    previous: list[SyncRecord]    # что записал прошлый sync


class SyncOut(TypedDict):
    records: list[SyncRecord]     # что записано теперь
    findings: list[Finding]       # находки, например шаг include в чужом файле CI


# logs: журналы запусков вне машины. ah workflow log зовет действие logs каждого подключенного модуля, который его объявил;
# имен модулей ядро не знает; в 2.0.0 его объявляет модуль CI - базы run.db заданий.

class LogsIn(TypedDict):
    change: NotRequired[int]      # PR задачи
    branch: NotRequired[str]      # ветка задачи


class RunDatabase(TypedDict):
    source: str                       # ci:<задание>
    path: str                         # скачанная база run.db


class LogsOut(TypedDict):
    databases: list[RunDatabase]      # базы заданий CI
