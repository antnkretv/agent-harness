"""Records of what ah sync wrote outside .ah/, kept on the machine."""

from collections.abc import Callable
from pathlib import Path

from ..api.types import SyncRecord
from ..config import machine
from ..messages import msg
from ..storage import FORMAT, Storage, open_storage

_SPACE = "sync"


# Ключ записи - владелец и проект через пробел: в id владельца пробела нет.
class SyncRecords:
    """What the last ah sync of each project wrote, by owner."""

    def __init__(self, project: Path, warn: Callable[[str], None]) -> None:
        self._project = str(project)
        place = directory()
        # Свой каталог между двумя проверками мог создать другой процесс.
        if not place.exists() and any(data.parent != place for data in place.parent.glob("v*/*")):
            warn(msg("state_starts_empty", place))
        self._storage: Storage = open_storage(place, lambda data, copy: warn(msg("state_put_aside", data, copy)))

    # В удаленном проекте и в том, где комплект убрали, снимать свои записи уже некому.
    def read(self) -> tuple[dict[str, list[SyncRecord]], dict[str, list[SyncRecord]]]:
        """Returns records of the project and of the other projects that still use the kit, both by owner."""
        own: dict[str, list[SyncRecord]] = {}
        others: dict[str, list[SyncRecord]] = {}
        with self._storage.reading() as group:
            for key, records in group.values(_SPACE).items():
                owner, _, project = key.partition(" ")
                if project == self._project:
                    own[owner] = records
                elif Path(project, ".ah", "config.yaml").is_file():
                    others.setdefault(owner, []).extend(records)
        return own, others

    # Пустой список их удаляет.
    def save(self, owner: str, records: list[SyncRecord]) -> None:
        """Replaces records of an owner."""
        key = f"{owner} {self._project}"
        with self._storage.writing() as group:
            if records:
                group.put(_SPACE, key, records)
            else:
                group.remove(_SPACE, key)


# Проекты на разных выпусках делят одну машину: общий каталог они откладывали бы в копию друг у друга
def directory() -> Path:
    """Returns the directory of the machine state in the format of this release."""
    return machine.state() / f"v{FORMAT}"
