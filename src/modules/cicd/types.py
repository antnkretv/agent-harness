"""Action types and CI/CD system extension interface of the cicd module."""
from typing import TYPE_CHECKING, Any, Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult, Empty, Finding, InitIn, InitOut, SyncIn, SyncOut

# Тип записи triggers ядро сверяет и в выпуске без движка.
if TYPE_CHECKING:
    from engine.api.types import LogsIn, LogsOut

TriggerOn = Literal["label", "mention", "schedule", "manual", "release", "event"]   # события строк cicd.triggers


# Запись настройки triggers: ключ - имя строки, вариант задает on. Поля on и with - ключевые слова Python,
# поэтому функциональная форма.

class _TriggerBase(TypedDict):
    workflow: NotRequired[str]        # по умолчанию - ключ строки
    stage: NotRequired[str]           # одно место этапа вместо всего workflow, тогда with - входы этапа и данные, которые он читает
    skip: NotRequired[list[str]]      # места или этапы, которые запуск пропускает
    environment: NotRequired[str]     # окружение из environments


_LabelTrigger = TypedDict("_LabelTrigger", {
    "on": Literal["label"],
    "label": str,                     # метка PR
    "with": NotRequired[dict[str, Any]],   # входы workflow или этапа
})
_ScheduleTrigger = TypedDict("_ScheduleTrigger", {
    "on": Literal["schedule"],
    "cron": NotRequired[str],         # вывод: снимок не называет поле
    "with": NotRequired[dict[str, Any]],
})
_PlainTrigger = TypedDict("_PlainTrigger", {
    "on": Literal["mention", "manual", "release"],
    "with": NotRequired[dict[str, Any]],
})
_EventTrigger = TypedDict("_EventTrigger", {
    "on": Literal["event"],
    "event": str,                     # полный тип события журнала <владелец>/<имя>
    "with": NotRequired[dict[str, Any]],   # сильнее одноименных полей данных события
})


class LabelTrigger(_TriggerBase, _LabelTrigger):
    pass


class ScheduleTrigger(_TriggerBase, _ScheduleTrigger):
    pass


class PlainTrigger(_TriggerBase, _PlainTrigger):
    pass


class EventTrigger(_TriggerBase, _EventTrigger):
    pass


Trigger: TypeAlias = LabelTrigger | ScheduleTrigger | PlainTrigger | EventTrigger
"""Entry of the triggers setting."""


# check: context, stack.prepare, если есть гейты с меткой ci, сами гейты и annotate; PR без метки git.label пропускается, коды выхода ядра 0-3
class CheckOut(TypedDict):
    skipped: bool                     # PR без метки git.label
    findings: list[Finding]


# ci: context, stack.prepare, engine.api.workflows.start(attended=False, agent, stage, skip); все роли идут в режиме headless
# Входы запуска дает событие строки, расширение кладет его в context:
# - label: номер PR - вход change, задача PR - вход issue;
# - mention: номер PR - вход change, задача - вход issue, комментарий - вход comment;
# - manual: значения формы - одноименные входы;
# - dispatch: задание своей строки, которое начало действие dispatch, его inputs - одноименные входы.
# Строку с on: event начинает только dispatch: действие event зовет его с полями данных события.
# Доходят только входы workflow строки, а у строки со stage - входы этапа и данные, которые он читает;
# with строки сильнее одноименных.
class CiIn(TypedDict):
    line: str                         # имя строки triggers


class CiOut(TypedDict):
    skipped: bool                     # событие не подходит строке или у PR нет метки git.label


# Событие задания CI; вариант задает on.

class _TriggerEventBase(TypedDict):
    author: NotRequired[str]          # кто вызвал; участник ли проекта - решает расширение
    issue: NotRequired[str]           # задача события, у PR - связанная с ним


_LabelEvent = TypedDict("_LabelEvent", {"on": Literal["label"], "label": str})
_MentionEvent = TypedDict("_MentionEvent", {
    "on": Literal["mention"],
    "mention": str,                   # обращение агента
    "comment": str,                   # id комментария с обращением
})
_ManualEvent = TypedDict("_ManualEvent", {"on": Literal["manual"], "inputs": dict[str, str]})
_DispatchEvent = TypedDict("_DispatchEvent", {
    "on": Literal["dispatch"],
    "row": str,                       # строка triggers, другим строкам событие не подходит
    "inputs": dict[str, str],
})
_PlainEvent = TypedDict("_PlainEvent", {"on": Literal["schedule", "release"]})


class LabelTriggerEvent(_TriggerEventBase, _LabelEvent):
    pass


class MentionTriggerEvent(_TriggerEventBase, _MentionEvent):
    pass


class ManualTriggerEvent(_TriggerEventBase, _ManualEvent):
    pass


class DispatchTriggerEvent(_TriggerEventBase, _DispatchEvent):
    pass


class PlainTriggerEvent(_TriggerEventBase, _PlainEvent):
    pass


TriggerEvent: TypeAlias = (
    LabelTriggerEvent | MentionTriggerEvent | ManualTriggerEvent | DispatchTriggerEvent | PlainTriggerEvent)
"""Event that started the CI job."""


class JobContext(TypedDict):
    job: str                          # имя задания для source ci:<задание> в журнале
    trusted: bool                     # задание с секретами, код PR не исполняет
    event: NotRequired[TriggerEvent]  # нет у ah cicd check
    change: NotRequired[int]          # номер PR
    labels: list[str]                 # метки PR; без метки git.label - ah cicd check и ah cicd ci пропускают
    base: str
    headSha: NotRequired[str]


class AnnotateIn(TypedDict):
    findings: list[Finding]
    summary: str                      # сводка шага задания


class GetChecksIn(TypedDict):
    headSha: str
    wait: NotRequired[int]            # срок ожидания итога, секунды; к сроку итога нет - error


class CheckJob(TypedDict):
    name: str                         # задание CI проекта
    state: Literal["success", "failure", "pending"]
    url: str


# PR не в базу проекта CI может не проверять: заданий на голове нет и к концу ожидания - success и пустой jobs
class GetChecksOut(TypedDict):
    state: Literal["success", "failure", "pending"]
    jobs: list[CheckJob]


# Запускает задание и ответа от него не ждет: итог дает get-job.
class RunJobIn(TypedDict):
    job: str                          # задание CI проекта из поля deploy окружения
    ref: str                          # ветка или тег: на коммите GitHub задание не запускает
    inputs: dict[str, str]            # входы задания
    protection: NotRequired[str]      # защищенное окружение CI/CD-системы


class RunJobOut(TypedDict):
    id: str
    url: str


class GetJobIn(TypedDict):
    id: str
    wait: NotRequired[int]            # срок ожидания итога, секунды; к сроку итога нет - error


class GetJobOut(TypedDict):
    state: Literal["success", "failure", "pending"]
    url: str


class DispatchIn(TypedDict):
    workflow: str                     # workflow строки row; не совпал с ней - error
    row: NotRequired[str]             # строка triggers, этап и пропуски задает она; нет - строка текущего задания, вне задания - error
    items: list[dict[str, Any]]       # элементы списка, например алерты; элемент дает только входы workflow, не дал ни одного - error, с одинаковыми входами - одно задание
    inputs: dict[str, str]            # общие входы workflow или этапа; числа и булевы - текстом


class DispatchOut(TypedDict):
    jobs: list[str]                   # адреса запущенных заданий


class GetSecretsOut(TypedDict):
    names: list[str]                  # имена секретов, заведенных в CI; значений нет


class Cicd(Protocol):
    """Interface of cicd.* extensions."""
    # есть CI проекта - находка с текстом шага ah cicd check; CI нет - пишет файл проверки PR
    def init(self, i: InitIn, /) -> ActionResult[InitOut]: ...
    # без triggers - убирает ah-run.yml
    def sync(self, i: SyncIn, /) -> ActionResult[SyncOut]: ...
    def context(self, i: Empty, /) -> ActionResult[JobContext]: ...
    def annotate(self, i: AnnotateIn, /) -> ActionResult[Empty]: ...
    def get_checks(self, i: GetChecksIn, /) -> ActionResult[GetChecksOut]: ...
    def run_job(self, i: RunJobIn, /) -> ActionResult[RunJobOut]: ...
    def get_job(self, i: GetJobIn, /) -> ActionResult[GetJobOut]: ...
    def dispatch(self, i: DispatchIn, /) -> ActionResult[DispatchOut]: ...
    # скачивает каталоги состояния из артефактов заданий, их содержимое не читает; его зовут ah workflow log show и export
    def logs(self, i: "LogsIn", /) -> "ActionResult[LogsOut]": ...
    def get_secrets(self, i: Empty, /) -> ActionResult[GetSecretsOut]: ...
