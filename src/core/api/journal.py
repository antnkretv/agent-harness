"""Sole access point for writing and reading the journal."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from .types import Event, TextRef

# Модули работают с объектами, JSON и SQL не трогают.


# Сверяет data со схемой объявленного типа, маскирует секреты; EventError, вне запуска - NoRun
def emit(type: str, data: Mapping[str, Any], *, step: str | None = None) -> Event:
    """Writes an event of the current run."""
    raise NotImplementedError


# без run - текущий запуск, вне запуска - NoRun
def read(*, run: str | None = None, types: Iterable[str] | None = None, step: str | None = None) -> Iterator[Event]:
    """Returns run events in order."""
    raise NotImplementedError


# вне запуска - NoRun
def store(text: str) -> TextRef:
    """Stores a long text in the long text table."""
    raise NotImplementedError


# вне запуска - NoRun
def text(ref: TextRef) -> str:
    """Returns the full text for a reference."""
    raise NotImplementedError


def mask(text: str) -> str:
    """Masks values of settings marked secret."""
    from ..config import current
    from ..journal.mask import mask as hide
    from ..refusal import Refusal
    from .types import ApiError

    try:
        return hide(text, current.load().secret_values())
    except Refusal as refusal:
        raise ApiError(str(refusal)) from None
