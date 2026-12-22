"""Machine database: what ah sync wrote outside .ah/."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from ..api.types import SyncRecord
from ..config import machine
from ..refusal import UNAVAILABLE, Refusal


SCHEMA = 1
"""Version of the database schema; a change of tables raises it."""


def _created(connection: sqlite3.Connection) -> bool:
    """Creates tables of an empty database; False when it has another schema."""
    connection.execute("BEGIN IMMEDIATE")
    if connection.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
        return bool(connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA)
    connection.execute("CREATE TABLE sync (project TEXT, owner TEXT, records TEXT, PRIMARY KEY (project, owner))")
    connection.execute(f"PRAGMA user_version = {SCHEMA}")
    return True


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    file = machine.state_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(file, timeout=30)) as connection, connection:
            known = _created(connection)
        if not known:
            file.replace(file.with_name(f"{file.name}.bak"))
        with closing(sqlite3.connect(file, timeout=30)) as connection, connection:
            if not known:
                _created(connection)
            yield connection
    except sqlite3.Error as error:
        raise Refusal(UNAVAILABLE, f"{file}: {error}") from None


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
