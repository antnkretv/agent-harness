"""Deletion of finished runs."""

from typing import NamedTuple

from core.config.project import Project
from core.storage import Storage

from ..messages import msg
from .log import STARTED, Record, Warn, unfinished
from .state import directory, opened


class Pruned(NamedTuple):
    """What the deletion did."""

    deleted: int            # сколько запусков удалено
    kept: int               # сколько законченных оставлено
    unfinished: list[str]   # id незаконченных: их сначала отменяют командой ah workflow cancel
    freed: int              # на сколько байт меньше стало хранилище


# Одной группой: журнал, данные этапов и длинные тексты, на которые больше никто не ссылается. Затем место на диске и отложенные
# копии другой версии формата: они старше любого запуска, поэтому остаются, пока законченных запусков меньше, чем keep.
# Архивы и состояние машины не трогает
def prune(storage: Storage, *, keep: int = 0, copies: bool = True) -> Pruned:
    """Deletes finished runs but the last ones by their start."""
    before = storage.size()
    with storage.writing() as group:
        left = unfinished(group)
        found = (Record(*body).event["run"] for body in group.records(labels={"type": [STARTED]}))
        finished = [run for run in found if run not in left]
        gone = finished[:-keep] if keep else finished
        for run in gone:
            group.drop(run)
    storage.compact()
    if copies and len(finished) >= keep:
        storage.discard_copies()
    return Pruned(len(gone), len(finished) - len(gone), left, max(before - storage.size(), 0))


def told(project: Project, keep: int, warn: Warn) -> None:
    """Deletes finished runs of a project and prints what is left."""
    place, fresh = directory(project), []
    if not place.is_dir():   # удаление журнал не заводит
        print(msg("runs_deleted", 0, 0, 0))
        return

    def aside(text: str) -> None:
        fresh.append(text)
        warn(text)

    storage = opened(place, aside)
    with storage.reading():   # данные другого формата уходят в копию здесь, и эту копию человек еще не видел
        pass
    done = prune(storage, keep=keep, copies=not fresh)
    print(msg("runs_deleted", done.deleted, done.kept, done.freed))
    for name in done.unfinished:
        print(msg("run_unfinished", name, name))
