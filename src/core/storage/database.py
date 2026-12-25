"""Storage in an SQLite database."""

import hashlib
import json
import sqlite3
import time
from collections.abc import Collection, Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from pathlib import Path
from typing import Any

from .contract import LOCK_WAIT, Reader, SetAside, Storage, StorageError, Writer

FORMAT = 2
"""Version of the tables."""

_FILE = "state.db"
_TABLES = (
    "CREATE TABLE records (number INTEGER PRIMARY KEY AUTOINCREMENT, stream TEXT NOT NULL, body TEXT NOT NULL)",
    "CREATE INDEX records_of_stream ON records (stream)",
    "CREATE TABLE labels (name TEXT, value TEXT, number INTEGER, PRIMARY KEY (name, value, number)) WITHOUT ROWID",
    "CREATE INDEX labels_of_record ON labels (number)",
    "CREATE TABLE entries (space TEXT, key TEXT, value TEXT NOT NULL, PRIMARY KEY (space, key)) WITHOUT ROWID",
    "CREATE TABLE texts (sha256 TEXT PRIMARY KEY, text TEXT NOT NULL)",
    "CREATE TABLE holders (stream TEXT, sha256 TEXT, PRIMARY KEY (stream, sha256)) WITHOUT ROWID",
    "CREATE INDEX holders_of_text ON holders (sha256)",
)


class DatabaseStorage(Storage):
    """Storage whose groups are transactions of one database file."""

    def __init__(self, directory: Path, set_aside: SetAside, *, wait: float = LOCK_WAIT) -> None:
        self._file = directory / _FILE
        self._set_aside = set_aside
        self._wait = wait

    @contextmanager
    def reading(self) -> Iterator[Reader]:
        with self._connection() as connection:
            connection.execute("BEGIN")
            yield _Group(connection)

    @contextmanager
    def writing(self) -> Iterator[Writer]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            yield _Group(connection)
            connection.execute("COMMIT")

    def size(self) -> int:
        total = 0
        for file in self._file.parent.glob(f"{_FILE}*"):
            # Журнал рядом с базой удаляет процесс, который закрыл ее последним.
            with suppress(FileNotFoundError):
                total += file.stat().st_size
        return total

    def compact(self) -> None:
        with self._connection() as connection:
            connection.execute("VACUUM")

    def discard_copies(self) -> None:
        for copy in self._file.parent.glob(f"{_FILE}.v*"):
            copy.unlink(missing_ok=True)

    # При закрытии незавершенное откатывается.
    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Opens the database with tables of this format."""
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise StorageError(str(error)) from None
        try:
            with closing(sqlite3.connect(self._file, timeout=self._wait, isolation_level=None)) as connection:
                if _format(connection) != FORMAT:
                    self._prepare(connection)
                yield connection
        # Половину суррогатной пары не записать в UTF-8.
        except (sqlite3.Error, UnicodeEncodeError) as error:
            raise StorageError(f"{self._file}: {error}") from None

    # База другого формата сначала уходит в копию.
    def _prepare(self, connection: sqlite3.Connection) -> None:
        """Creates the tables."""
        self._turn_wal_on(connection)
        connection.execute("BEGIN IMMEDIATE")
        found = _format(connection)
        if found != FORMAT:   # пока ждали блокировку, таблицы мог создать другой процесс
            copy = self._copied(connection, found) if _has_tables(connection) else None
            for statement in (*_TABLES, f"PRAGMA user_version = {FORMAT}"):
                connection.execute(statement)
            connection.execute("COMMIT")
            if copy:
                self._set_aside(self._file, copy)
        else:
            connection.execute("COMMIT")

    # Режим хранится в файле базы.
    def _turn_wal_on(self, connection: sqlite3.Connection) -> None:
        """Lets readers work next to a writer."""
        deadline = time.monotonic() + self._wait
        while True:
            try:
                connection.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError:
                # Смена режима не ждет чужую блокировку сама, хотя предел ожидания у соединения есть.
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.01)

    def _copied(self, connection: sqlite3.Connection, version: int) -> Path:
        """Copies the database next to it under a new name and empties it."""
        name, number = f"{_FILE}.v{version}", 1
        while (copy := self._file.with_name(f"{name}{f'-{number}' if number > 1 else ''}.bak")).exists():
            number += 1
        part = self._file.with_name(f"{name}.part")
        part.unlink(missing_ok=True)
        # Переименование прошло бы мимо блокировки базы, и второй процесс убрал бы в копию уже новую.
        with closing(sqlite3.connect(self._file)) as source, closing(sqlite3.connect(part)) as target:
            source.backup(target)
        part.rename(copy)
        for kind, table in connection.execute("SELECT type, name FROM sqlite_master WHERE type IN ('table', 'view') "
                                              "AND name NOT LIKE 'sqlite_%'").fetchall():
            connection.execute(f'DROP {kind} "{table}"')
        return copy


class _Group(Writer):
    """Operations inside one transaction."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def records(self, stream: str | None = None, labels: Mapping[str, Collection[str]] | None = None) -> list[Any]:
        conditions, given = ["1"], []
        if stream is not None:
            conditions.append("stream = ?")
            given.append(stream)
        for name, values in (labels or {}).items():
            conditions.append("number IN (SELECT number FROM labels WHERE name = ? AND value IN "
                              f"({', '.join('?' * len(values))}))")
            given += [name, *values]
        found = self._connection.execute(f"SELECT body FROM records WHERE {' AND '.join(conditions)} ORDER BY number", given)
        return [json.loads(body) for body, in found]

    def value(self, space: str, key: str) -> Any:
        found = self._connection.execute("SELECT value FROM entries WHERE space = ? AND key = ?", (space, key)).fetchone()
        return json.loads(found[0]) if found else None

    def values(self, space: str) -> dict[str, Any]:
        found = self._connection.execute("SELECT key, value FROM entries WHERE space = ? ORDER BY key", (space,))
        return {key: json.loads(value) for key, value in found}

    def text(self, sha256: str) -> str | None:
        found = self._connection.execute("SELECT text FROM texts WHERE sha256 = ?", (sha256,)).fetchone()
        return found[0] if found else None

    def append(self, stream: str, labels: Mapping[str, str], body: Any) -> None:
        number = self._connection.execute("INSERT INTO records (stream, body) VALUES (?, ?)", (stream, json.dumps(body))).lastrowid
        self._connection.executemany("INSERT INTO labels VALUES (?, ?, ?)", [(name, value, number) for name, value in labels.items()])

    def put(self, space: str, key: str, value: Any) -> None:
        self._connection.execute("INSERT OR REPLACE INTO entries VALUES (?, ?, ?)", (space, key, json.dumps(value)))

    def remove(self, space: str, key: str) -> None:
        self._connection.execute("DELETE FROM entries WHERE space = ? AND key = ?", (space, key))

    def keep(self, stream: str, text: str) -> str:
        sha256 = hashlib.sha256(text.encode()).hexdigest()
        self._connection.execute("INSERT OR IGNORE INTO texts VALUES (?, ?)", (sha256, text))
        self._connection.execute("INSERT OR IGNORE INTO holders VALUES (?, ?)", (stream, sha256))
        return sha256

    def drop(self, stream: str) -> None:
        for statement in (
            "DELETE FROM labels WHERE number IN (SELECT number FROM records WHERE stream = ?)",
            "DELETE FROM records WHERE stream = ?",
            "DELETE FROM texts WHERE sha256 IN (SELECT sha256 FROM holders WHERE stream = ?1 EXCEPT "
            "SELECT sha256 FROM holders WHERE stream <> ?1)",
            "DELETE FROM holders WHERE stream = ?",
        ):
            self._connection.execute(statement, (stream,))


def _format(connection: sqlite3.Connection) -> int:
    version: int = connection.execute("PRAGMA user_version").fetchone()[0]
    return version


def _has_tables(connection: sqlite3.Connection) -> bool:
    count: int = connection.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    return count > 0
