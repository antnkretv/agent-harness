"""Sole access point for writing and reading the journal."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from core.api.types import ApiError, TextRef

from ..messages import msg
from .types import Event, EventError

# Модули работают с объектами: где и в каком виде лежит журнал, знает хранилище под службами engine/journal/.


# Сверяет data со схемой объявленного типа, маскирует секреты; EventError, вне запуска - NoRun
def emit(type: str, data: Mapping[str, Any], *, step: str | None = None) -> Event:
    """Writes an event of the current run."""
    from ..journal.declared import draft
    from ..run.here import live

    here = live()
    visit, open_ = here.run.visit, here.run.step
    found, wrong = draft(here.config, type, data, visit.place if visit else None, step or (open_.step if open_ else None))
    if wrong:
        raise EventError(wrong)
    return here.emit(found)[0]


# без run - текущий запуск, вне запуска - NoRun. Отдает события запуска и своего места: что сделали другие места, говорят данные
# (engine.api.data), и только те, которые этап объявил
def read(*, run: str | None = None, types: Iterable[str] | None = None, step: str | None = None) -> Iterator[Event]:
    """Returns run events in order."""
    from ..run.here import live

    here = live()
    visit, wanted = here.run.visit, None if types is None else set(types)
    place = visit.place if visit else None
    for event, _, _ in here.journal.records(run or here.run.id):
        own = run not in (None, here.run.id) or event.get("stage") in (None, place)
        if own and (wanted is None or event["type"] in wanted) and step in (None, event.get("step")):
            yield event


# вне запуска - NoRun
def store(text: str) -> TextRef:
    """Stores a long text by its hash."""
    from ..run.here import live

    return live().keep(text)


# вне запуска - NoRun
def text(ref: TextRef) -> str:
    """Returns the full text for a reference."""
    from ..run.here import live

    found = live().journal.text(ref)
    if found is None:
        raise ApiError(msg("text_none", ref["sha256"]))
    return found
