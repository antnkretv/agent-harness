"""Sole access point for writing and reading the journal."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from .types import Event, TextRef

# Модули работают с объектами, JSON и SQL не трогают.


# сверяет data со схемой объявленного типа, маскирует секреты
def emit(type: str, data: Mapping[str, Any], *, step: str | None = None) -> Event:
    """Writes an event of the current run."""
    raise NotImplementedError


# без run - текущий запуск
def read(*, run: str | None = None, types: Iterable[str] | None = None, step: str | None = None) -> Iterator[Event]:
    """Returns run events in order."""
    raise NotImplementedError


def store(text: str) -> TextRef:
    """Stores a long text in the long text table."""
    raise NotImplementedError


def text(ref: TextRef) -> str:
    """Returns the full text for a reference."""
    raise NotImplementedError


def mask(text: str) -> str:
    """Masks values of settings marked secret."""
    raise NotImplementedError
