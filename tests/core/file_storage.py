"""Second adapter of the storage contract: one JSON file replaced as a whole. It lives only in tests and shows that services
do not depend on the adapter of the kit."""

import fcntl
import hashlib
import json
import os
import time
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.storage.contract import LOCK_WAIT, Reader, SetAside, Storage, StorageError, Writer

FORMAT = 1
EMPTY: dict[str, Any] = {"records": [], "values": {}, "texts": {}}


class FileStorage(Storage):
    """Storage whose groups are versions of one file."""

    def __init__(self, directory: Path, set_aside: SetAside, *, wait: float = LOCK_WAIT) -> None:
        self._file = directory / "state.json"
        self._set_aside = set_aside
        self._wait = wait

    @contextmanager
    def reading(self) -> Iterator[Reader]:
        if self._read()["format"] != FORMAT:
            with self.writing():
                pass
        yield _Group(self._read())

    @contextmanager
    def writing(self) -> Iterator[Writer]:
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise StorageError(str(error)) from None
        with (self._file.with_name("lock")).open("w") as lock:
            self._take(lock.fileno())
            data = self._read()
            if data["format"] != FORMAT:
                data = self._emptied(data["format"])
            yield _Group(data)
            part = self._file.with_suffix(".part")
            part.write_text(json.dumps(data), encoding="utf-8")
            os.replace(part, self._file)

    def size(self) -> int:
        return sum(file.stat().st_size for file in self._file.parent.glob("*"))

    def compact(self) -> None:
        """Every group writes the file anew without what is removed."""

    def discard_copies(self) -> None:
        for copy in self._file.parent.glob("*.bak"):
            copy.unlink()

    def _take(self, lock: int) -> None:
        deadline = time.monotonic() + self._wait
        while True:
            try:
                return fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise StorageError(f"{self._file}: locked") from None
                time.sleep(0.01)

    def _read(self) -> dict[str, Any]:
        try:
            data: dict[str, Any] = json.loads(self._file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"format": FORMAT, **json.loads(json.dumps(EMPTY))}
        except ValueError as error:
            raise StorageError(f"{self._file}: {error}") from None
        return data

    def _emptied(self, version: int) -> dict[str, Any]:
        number = len(list(self._file.parent.glob("*.bak")))
        copy = self._file.with_name(f"state.json.v{version}-{number}.bak")
        os.replace(self._file, copy)
        self._set_aside(self._file, copy)
        return self._read()


class _Group(Writer):
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def records(self, stream: str | None = None, labels: Mapping[str, Collection[str]] | None = None) -> list[Any]:
        return [record["body"] for record in self._data["records"] if stream in (None, record["stream"])
                and all(record["labels"].get(name) in values for name, values in (labels or {}).items())]

    def value(self, space: str, key: str) -> Any:
        return self._data["values"].get(space, {}).get(key)

    def values(self, space: str) -> dict[str, Any]:
        return dict(self._data["values"].get(space, {}))

    def text(self, sha256: str) -> str | None:
        found = self._data["texts"].get(sha256)
        return found["text"] if found else None

    def append(self, stream: str, labels: Mapping[str, str], body: Any) -> None:
        self._data["records"].append({"stream": stream, "labels": dict(labels), "body": body})

    def put(self, space: str, key: str, value: Any) -> None:
        self._data["values"].setdefault(space, {})[key] = value

    def remove(self, space: str, key: str) -> None:
        self._data["values"].get(space, {}).pop(key, None)

    def keep(self, stream: str, text: str) -> str:
        sha256 = hashlib.sha256(text.encode()).hexdigest()
        holders = self._data["texts"].setdefault(sha256, {"text": text, "streams": []})["streams"]
        if stream not in holders:
            holders.append(stream)
        return sha256

    def drop(self, stream: str) -> None:
        self._data["records"] = [record for record in self._data["records"] if record["stream"] != stream]
        for held in self._data["texts"].values():
            held["streams"] = [holder for holder in held["streams"] if holder != stream]
        self._data["texts"] = {sha256: held for sha256, held in self._data["texts"].items() if held["streams"]}
