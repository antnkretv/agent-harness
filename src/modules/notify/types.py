"""Contract of the notify module: journal event subscribers."""
from typing import NotRequired, Protocol, TypedDict

from core.api.types import ActionResult
from engine.api.types import Event


class SendIn(TypedDict):
    event: Event                      # событие после записи в журнал
    text: str                         # текст по шаблону владельца события  # вывод: рендер делает движок


class SendOut(TypedDict):
    target: str                       # id комментария или сообщения; по нему следующий текст идет в тред


class NotifySent(TypedDict):
    event: str                        # полный тип доставленного события
    extension: str                    # расширение-подписчик
    target: str                       # id комментария или сообщения


class NotifyFailed(TypedDict):
    event: str                        # полный тип события
    extension: str                    # расширение-подписчик
    cause: str                        # причина сбоя доставки: cause статуса error действия send
    target: NotRequired[str]          # куда пытались доставить


class Notifier(Protocol):
    """Interface of notify.* extensions."""
    # сбой доставки на workflow не влияет
    def send(self, i: SendIn, /) -> ActionResult[SendOut]: ...
