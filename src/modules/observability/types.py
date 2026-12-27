"""Contract of the observability module: alerts and telemetry queries."""
# вывод: поля типов - из команд разбора 1.x (alerts, prom, loki, traces, trace, labels)
from typing import Literal, NotRequired, Protocol, TypeAlias, TypedDict

from core.api.types import ActionResult

Signal = Literal["metrics", "logs", "traces"]


# module.json: "capabilities": "SourceCapabilities"; у источника алертов capabilities нет
class SourceCapabilities(TypedDict):
    signal: Signal                    # вид телеметрии; по нему модуль выбирает расширение для query


class AlertsIn(TypedDict):
    environment: NotRequired[str]     # окружение из environments, сверяется с меткой environment; пусто - все
                                      # алерт без этой метки проходит отбор любого окружения
    alert: NotRequired[str]           # ключ из Alert.alert, отдает все алерты с ним, и заглушенные; пусто - все активные
    matchers: NotRequired[list[str]]  # фильтр алертов вида name="value"


class Alert(TypedDict):
    alert: str                        # ключ alertname/<component>[/<group>], без метки компонента "-"; у нескольких алертов может совпасть
    fingerprint: str                  # id алерта у источника
    labels: dict[str, str]            # метки, в том числе alertname
    annotations: dict[str, str]       # описание и ссылки алерта
    startsAt: str                     # начало, RFC 3339
    status: Literal["firing", "resolved"]
    url: NotRequired[str]             # ссылка на источник алерта


class AlertsOut(TypedDict):
    alerts: list[Alert]               # сработавшие алерты


# Запрос телеметрии; вариант задает op.

class _QueryBase(TypedDict):
    signal: Signal                    # вид телеметрии
    start: str                        # начало окна, RFC 3339
    end: str                          # конец окна, RFC 3339
    limit: NotRequired[int]           # предел строк ответа


class ExprQuery(_QueryBase):
    op: Literal["query"]
    expr: str                         # запрос на языке протокола: PromQL, LogQL, TraceQL


class LabelsQuery(_QueryBase):
    op: Literal["labels"]             # список меток


class TraceQuery(_QueryBase):
    op: Literal["trace"]
    traceId: str                      # id трассы


QueryIn: TypeAlias = ExprQuery | LabelsQuery | TraceQuery
"""Read-only telemetry query."""


class QueryOut(TypedDict):
    result: object                    # ответ API протокола в JSON
    truncated: bool                   # ответ обрезан по limit


# Источник реализует одно из действий по виду сигнала: alertmanager - alerts, prometheus, loki, tempo - query.

class AlertSource(Protocol):
    """Observability extension that serves alerts."""
    def alerts(self, i: AlertsIn, /) -> ActionResult[AlertsOut]: ...


class TelemetrySource(Protocol):
    """Observability extension that serves telemetry queries."""
    def query(self, i: QueryIn, /) -> ActionResult[QueryOut]: ...
