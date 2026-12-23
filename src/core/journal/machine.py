"""State of the machine: what ah sync wrote outside .ah/."""

from collections.abc import Callable
from pathlib import Path

from ..api.types import SyncRecord
from ..config import machine
from ..messages import msg
from ..storage import Storage, open_storage


class SyncRecords:
    """What the last ah sync of a project wrote, by owner."""

    def __init__(self, project: Path, warn: Callable[[str], None]) -> None:
        self._space = f"sync:{project}"
        self._storage: Storage = open_storage(
            machine.state(), lambda place, copy: warn(msg("state_put_aside", place, copy)))

    def read(self) -> dict[str, list[SyncRecord]]:
        """Returns records of every owner that has them."""
        with self._storage.reading() as group:
            return group.values(self._space)

    def save(self, owner: str, records: list[SyncRecord]) -> None:
        """Replaces records of an owner; an empty list removes them."""
        with self._storage.writing() as group:
            if records:
                group.put(self._space, owner, records)
            else:
                group.remove(self._space, owner)
