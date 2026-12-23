"""Sole access point for writing and reading the journal."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from core.api.types import TextRef

from .types import Event

# Модули работают с объектами: где и в каком виде лежит журнал, знает хранилище под службами engine/journal/.


# Сверяет data со схемой объявленного типа, маскирует секреты; EventError, вне запуска - NoRun
def emit(type: str, data: Mapping[str, Any], *, step: str | None = None) -> Event:
    """Writes an event of the current run."""
    raise NotImplementedError


# без run - текущий запуск, вне запуска - NoRun. Отдает события запуска и своего места: что сделали другие места, говорят данные
# (engine.api.data), и только те, которые этап объявил
def read(*, run: str | None = None, types: Iterable[str] | None = None, step: str | None = None) -> Iterator[Event]:
    """Returns run events in order."""
    raise NotImplementedError


# вне запуска - NoRun
def store(text: str) -> TextRef:
    """Stores a long text by its hash."""
    raise NotImplementedError


# вне запуска - NoRun
def text(ref: TextRef) -> str:
    """Returns the full text for a reference."""
    raise NotImplementedError
