"""Action types and CI/CD system extension interface of the cicd module."""
from typing import Any, Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult, Empty, Finding, InitIn, InitOut, SyncIn, SyncOut
from engine.api.types import LogsIn, LogsOut

TriggerOn = Literal["label", "mention", "schedule", "manual", "release", "review"]   # события строк cicd.triggers; review - вывод


# Запись настройки triggers: ключ - имя строки, вариант задает on. Поля on и with - ключевые слова Python,
# поэтому функциональная форма.
# review - отзыв на PR с меткой ah; строка develop с with.from: fix ведет задачу с шага fix.

class _TriggerBase(TypedDict):
    workflow: NotRequired[str]        # по умолчанию - ключ строки
    environment: NotRequired[str]     # окружение из environments


_LabelTrigger = TypedDict("_LabelTrigger", {
    "on": Literal["label"],
    "label": str,                     # метка PR
    "with": NotRequired[dict[str, Any]],   # входные параметры workflow, в том числе skill и parallel
})
_ScheduleTrigger = TypedDict("_ScheduleTrigger", {
    "on": Literal["schedule"],
    "cron": NotRequired[str],         # вывод: снимок не называет поле
    "with": NotRequired[dict[str, Any]],
})
_PlainTrigger = TypedDict("_PlainTrigger", {
    "on": Literal["mention", "manual", "release", "review"],
    "with": NotRequired[dict[str, Any]],
})


class LabelTrigger(_TriggerBase, _LabelTrigger):
    pass


class ScheduleTrigger(_TriggerBase, _ScheduleTrigger):
    pass


class PlainTrigger(_TriggerBase, _PlainTrigger):
    pass


Trigger: TypeAlias = LabelTrigger | ScheduleTrigger | PlainTrigger
"""Entry of the triggers setting."""


# check: PR без метки ah пропускается, коды выхода ядра 0-3
class CheckOut(TypedDict):
    skipped: bool                     # PR без метки ah
    findings: list[Finding]


# ci: context, stack.prepare, engine.api.workflows.start(attended=False, agent); все роли идут в режиме headless
class CiIn(TypedDict):
    line: str                         # имя строки triggers


class CiOut(TypedDict):
    skipped: bool                     # событие не подходит строке или у PR нет метки ah
    run: NotRequired[str]             # id запуска в run.db задания


# Событие задания CI; вариант задает on.

class _TriggerEventBase(TypedDict):
    author: NotRequired[str]          # кто вызвал; участник ли проекта - решает расширение
    issue: NotRequired[str]           # задача события


_LabelEvent = TypedDict("_LabelEvent", {"on": Literal["label"], "label": str})
_MentionEvent = TypedDict("_MentionEvent", {"on": Literal["mention"], "mention": str})       # обращение агента
_ReviewEvent = TypedDict("_ReviewEvent", {"on": Literal["review"], "verdict": str})         # вердикт отзыва на PR (вывод)
_ManualEvent = TypedDict("_ManualEvent", {"on": Literal["manual"], "inputs": dict[str, str]})
_PlainEvent = TypedDict("_PlainEvent", {"on": Literal["schedule", "release"]})


class LabelTriggerEvent(_TriggerEventBase, _LabelEvent):
    pass


class MentionTriggerEvent(_TriggerEventBase, _MentionEvent):
    pass


class ReviewTriggerEvent(_TriggerEventBase, _ReviewEvent):
    pass


class ManualTriggerEvent(_TriggerEventBase, _ManualEvent):
    pass


class PlainTriggerEvent(_TriggerEventBase, _PlainEvent):
    pass


TriggerEvent: TypeAlias = (
    LabelTriggerEvent | MentionTriggerEvent | ReviewTriggerEvent | ManualTriggerEvent | PlainTriggerEvent
)
"""Event that started the CI job."""


class JobContext(TypedDict):
    job: str                          # имя задания для source ci:<задание> в журнале
    trusted: bool                     # задание с секретами, код PR не исполняет
    event: NotRequired[TriggerEvent]  # нет у ah cicd check
    change: NotRequired[int]          # номер PR
    labels: list[str]                 # метки PR; без метки ah - ah cicd check и ah cicd ci пропускают
    base: str
    headSha: NotRequired[str]


class AnnotateIn(TypedDict):
    findings: list[Finding]
    summary: str                      # сводка шага задания


class GetChecksIn(TypedDict):
    headSha: str
    wait: NotRequired[int]            # срок ожидания итога, секунды


class CheckJob(TypedDict):
    name: str                         # задание CI проекта
    state: Literal["success", "failure", "pending"]
    url: str


class GetChecksOut(TypedDict):
    state: Literal["success", "failure", "pending"]
    jobs: list[CheckJob]


class RunJobIn(TypedDict):
    job: str                          # задание CI проекта из поля deploy окружения
    ref: str
    inputs: dict[str, str]            # версия, режим release, prerelease или rollback
    protection: NotRequired[str]      # защищенное окружение CI/CD-системы


class RunJobOut(TypedDict):
    state: Literal["success", "failure"]
    url: str


class DispatchIn(TypedDict):
    workflow: str                     # имя workflow для каждого задания
    items: list[dict[str, Any]]       # элементы списка, например алерты; каждое задание получает один
    inputs: dict[str, str]            # общие входы workflow


class DispatchOut(TypedDict):
    jobs: list[str]                   # адреса запущенных заданий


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
    def dispatch(self, i: DispatchIn, /) -> ActionResult[DispatchOut]: ...
    # его зовет ah workflow log
    def logs(self, i: LogsIn, /) -> ActionResult[LogsOut]: ...
