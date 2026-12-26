"""Shared types of core.api."""

from typing import Any, Generic, Literal, NotRequired, Protocol, TypeAlias, TypedDict, TypeVar

# --- statuses and modes ---

# local - .ah/ в .git/info/exclude, project - .ah/ в git
InstallMode = Literal["local", "project"]
"""Installation mode."""


# out: "Empty" и in: "Empty" в module.json
class Empty(TypedDict):
    """Empty action input or output."""


# Строка идет в текст как есть, null - пустой строкой, число и bool - как в JSON, список - пунктами "- ", объект - парами
# "ключ: значение" через "; ", вложенное глубже - JSON. Имени в шаблоне нет - значение не печатается.
Slots: TypeAlias = dict[str, Any]
"""Values of template slots."""


# полный текст пишет в журнал тот, кто его ведет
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
    fix: str  # команда исправления, ее печатает ah doctor  # вывод: имя поля


class Finding(TypedDict):
    """Finding of a gate or a doctor check."""

    ruleId: str                                                           # id гейта или проверки <владелец>/<имя>
    message: Message                                                      # что не так
    level: NotRequired[Literal["none", "note", "warning", "error"]]       # уровень SARIF
    locations: NotRequired[list[Location]]                                # файл и строка
    baselineState: NotRequired[Literal["new", "unchanged", "updated", "absent"]]  # unchanged - есть и на базовой ветке
    properties: NotRequired[FindingProperties]                            # поля комплекта


# --- gates ---

GateFormat = Literal["exit-code", "lines", "pattern", "sarif", "junit"]
"""Gate output format."""


class _GateBase(TypedDict):
    gate: str                        # id гейта
    output: NotRequired[TextRef]     # весь вывод команды гейта, если вызвавший его хранит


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


class GateInput(TypedDict):
    """Input of a gate written in Python."""

    gate: str                        # id гейта
    files: list[str]                 # измененные файлы в охвате
    base: str                        # коммит базы диффа
    params: dict[str, Any]           # параметры гейта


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


# файла нет, он не читается или в нем не YAML
class DataError(ApiError):
    """File cannot be read as data."""


# шаблона <владелец>/<имя> нет ни у одного владельца
class TemplateMissing(ApiError):
    """Template not found."""


# --- process ---

class ProcessResult(TypedDict):
    exitCode: int     # код выхода; 126 и 127 - инструмент не запустился
    output: str       # stdout и stderr целиком
    timedOut: bool    # группа завершена по таймауту


class HttpResponse(TypedDict):
    """Answer of a server."""
    status: int
    headers: dict[str, str]           # имена строчными буквами
    body: bytes


# --- protocol ---

# Встроенное расширение получает вход и выход действий объектами, свое расширение с кодом -
# JSON: ActionRequest через stdin, ActionResult через stdout.

# вызывающий дописывает свои поля
class ActionContext(TypedDict):
    """Context of an action call."""

    root: str                           # корень репозитория
    workdir: str                        # рабочая копия git
    mode: InstallMode                   # режим установки
    source: str                         # откуда вызов: local или <место>:<задание>
    settings: dict[str, Any]            # действующие настройки владельца действия, секреты только его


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
    events: NotRequired[list[EmittedEvent]]     # события действия, их записывает вызывающий


class ActionFailure(TypedDict):
    status: Literal["failure"]
    findings: list[Finding]                     # находки
    events: NotRequired[list[EmittedEvent]]     # события действия, их записывает вызывающий


class ActionError(TypedDict):
    status: Literal["error"]
    cause: str                                  # причина для человека и журнала


class ActionPending(TypedDict):
    status: Literal["pending"]
    events: NotRequired[list[EmittedEvent]]     # события действия, их записывает вызывающий


ActionResult: TypeAlias = ActionSuccess[T] | ActionFailure | ActionError | ActionPending
"""Output envelope of an action."""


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
    findings: list[Finding]       # находки, например запись, которую человек вносит в чужой файл сам
    config: dict[str, Any]        # отличия от умолчаний для раздела модуля в конфиге


# sync: файлы и записи вне .ah/ по ah sync. Список записанного ядро хранит в базе машины.

# Записанное: расхождение хеша называет ah doctor.

class SyncFile(TypedDict):
    path: str                         # свой файл
    kind: Literal["file"]
    sha256: str                       # хеш записанного


class SyncEntry(TypedDict):
    path: str                         # чужой файл, например настройки пользователя
    kind: Literal["entry"]
    key: str                          # ключ записи в чужом файле
    sha256: str                       # хеш записанного


SyncRecord: TypeAlias = SyncFile | SyncEntry
"""What ah sync wrote."""


class SyncIn(TypedDict):
    remove: bool                  # ah sync --remove: убрать записанное
    previous: list[SyncRecord]    # что записал прошлый sync
    others: NotRequired[list[SyncRecord]]  # что записано в других проектах машины с .ah/config.yaml; их записи в общем файле остаются


class SyncOut(TypedDict):
    records: list[SyncRecord]     # что записано теперь
    findings: list[Finding]       # находки, например запись, которой не хватает в чужом файле
