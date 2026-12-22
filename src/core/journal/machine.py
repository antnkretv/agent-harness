"""Machine database: what ah sync wrote outside .ah/."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..api.types import SyncRecord
from ..config import machine
from ..refusal import UNAVAILABLE, Refusal


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    file = machine.state_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(file, timeout=30)
    try:
        with connection:
            connection.execute("CREATE TABLE IF NOT EXISTS sync (project TEXT, owner TEXT, records TEXT, "
                               "PRIMARY KEY (project, owner))")
            yield connection
    except sqlite3.Error as error:
        raise Refusal(UNAVAILABLE, f"{file}: {error}") from None
    finally:
        connection.close()


def synced(project: Path) -> dict[str, list[SyncRecord]]:
    """Returns records of the last sync by owner."""
    with _database() as connection:
        rows = connection.execute("SELECT owner, records FROM sync WHERE project = ?", (str(project),)).fetchall()
    return {owner: json.loads(records) for owner, records in rows}


def save_sync(project: Path, owner: str, records: list[SyncRecord]) -> None:
    """Replaces records of an owner; an empty list removes them."""
    with _database() as connection:
        if records:
            connection.execute("INSERT OR REPLACE INTO sync VALUES (?, ?, ?)",
                               (str(project), owner, json.dumps(records)))
        else:
            connection.execute("DELETE FROM sync WHERE project = ? AND owner = ?", (str(project), owner))
