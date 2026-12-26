"""Records of what ah sync wrote outside .ah/, kept on the machine."""

from collections.abc import Callable
from pathlib import Path

from ..api.types import SyncRecord
from ..config import machine
from ..messages import msg
from ..storage import FORMAT, Storage, open_storage


class SyncRecords:
    """What the last ah sync of a project wrote, by owner."""

    def __init__(self, project: Path, warn: Callable[[str], None]) -> None:
        self._space = f"sync:{project}"
        place = directory()
        # Свой каталог между двумя проверками мог создать другой процесс.
        if not place.exists() and any(data.parent != place for data in place.parent.glob("v*/*")):
            warn(msg("state_starts_empty", place))
        self._storage: Storage = open_storage(place, lambda data, copy: warn(msg("state_put_aside", data, copy)))

    def read(self) -> dict[str, list[SyncRecord]]:
        """Returns records of every owner that has them."""
        with self._storage.reading() as group:
            return group.values(self._space)

    # Пустой список их удаляет.
    def save(self, owner: str, records: list[SyncRecord]) -> None:
        """Replaces records of an owner."""
        with self._storage.writing() as group:
            if records:
                group.put(self._space, owner, records)
            else:
                group.remove(self._space, owner)


# Проекты на разных выпусках делят одну машину: общий каталог они откладывали бы в копию друг у друга
def directory() -> Path:
    """Returns the directory of the machine state in the format of this release."""
    return machine.state() / f"v{FORMAT}"
