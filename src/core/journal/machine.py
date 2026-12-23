"""Machine database: what ah sync wrote outside .ah/."""

import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from ..api.types import SyncRecord
from ..config import machine
from ..messages import msg
from ..refusal import UNAVAILABLE, Refusal


_SCHEMA = 1
"""Version of the database schema; a change of tables raises it."""


def _put_aside(connection: sqlite3.Connection, file: Path) -> None:
    """Copies a database of another schema to .bak and empties it."""
    copy = file.with_name(f"{file.name}.bak")
    copy.unlink(missing_ok=True)
    # Переименование прошло бы мимо блокировки SQLite, и второй процесс убрал бы в копию уже новую базу.
    with closing(sqlite3.connect(file)) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    for kind, name in connection.execute("SELECT type, name FROM sqlite_master WHERE type IN ('table', 'view') "
                                         "AND name NOT LIKE 'sqlite_%'").fetchall():
        connection.execute(f'DROP {kind} "{name}"')
    print(f"ah: {msg('state_put_aside', file, copy)}", file=sys.stderr)


def _prepare(connection: sqlite3.Connection, file: Path) -> None:
    """Takes the write lock and creates tables unless they have the current schema."""
    connection.execute("BEGIN IMMEDIATE")
    if connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA:
        return
    if connection.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
        _put_aside(connection, file)
    connection.execute("CREATE TABLE sync (project TEXT, owner TEXT, records TEXT, PRIMARY KEY (project, owner))")
    connection.execute(f"PRAGMA user_version = {_SCHEMA}")


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    file = machine.state_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(file, timeout=30)) as connection, connection:
            _prepare(connection, file)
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
