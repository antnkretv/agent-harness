"""Contract of a storage: the same scenarios for every adapter."""

import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.storage import StorageError
from core.storage.database import storage as database
from tests.conftest import SRC
from tests.core import file_storage

ADAPTERS = {"database": (database, "DatabaseStorage"), "file": (file_storage, "FileStorage")}
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(params=ADAPTERS)
def adapter(request):
    """Module of an adapter and its class."""
    module, name = ADAPTERS[request.param]
    return module, getattr(module, name)


@pytest.fixture
def aside():
    """Data that went to a copy, as the callers were told."""
    return []


@pytest.fixture
def directory(tmp_path):
    return tmp_path / "deep" / "state"


@pytest.fixture
def storage(adapter, directory, aside):
    return adapter[1](directory, lambda place, copy: aside.append((place, copy)))


def process(adapter, directory, code, *args):
    """Starts a process that runs the code with the storage of the same directory."""
    module, kind = adapter
    lines = ["import os, signal, sys, time", "from pathlib import Path", f"from {module.__name__} import {kind.__name__}",
             f"storage = {kind.__name__}(Path(sys.argv[1]), lambda place, copy: print(copy))", code]
    return subprocess.Popen([sys.executable, "-c", "\n".join(lines), str(directory), *map(str, args)], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT, env={"PYTHONPATH": f"{SRC}:{ROOT}"})


def finished(processes):
    outputs = [process.communicate(timeout=60) for process in processes]
    assert [process.returncode for process in processes] == [0] * len(processes), outputs
    return [out for out, _ in outputs]


def fill(storage):
    with storage.writing() as group:
        for number in range(3):
            group.append("a", {"type": "even" if number % 2 == 0 else "odd", "step": "x"}, {"n": number})
        group.append("b", {"type": "even"}, {"n": 3, "text": "тире - \u2014"})


def test_records_keep_the_order_and_are_chosen_by_stream_and_labels(storage):
    fill(storage)
    with storage.reading() as group:
        assert [body["n"] for body in group.records()] == [0, 1, 2, 3]
        assert [body["n"] for body in group.records("a")] == [0, 1, 2]
        assert [body["n"] for body in group.records("a", {"type": ["even"]})] == [0, 2]
        assert [body["n"] for body in group.records(labels={"type": ["even"]})] == [0, 2, 3]
        assert [body["n"] for body in group.records(labels={"type": ["even", "odd"], "step": ["x"]})] == [0, 1, 2]
        assert group.records("a", {"type": []}) == group.records("c") == group.records(labels={"place": ["x"]}) == []


def test_value_is_replaced_and_removed(storage):
    with storage.writing() as group:
        group.put("first", "k", {"a": [1, None]})
        group.put("second", "k", 1)
        group.put("first", "k", "new")
        assert group.value("first", "k") == "new"
    with storage.writing() as group:
        group.remove("second", "k")
        group.remove("second", "none")
    with storage.reading() as group:
        assert (group.values("first"), group.values("second"), group.value("second", "k")) == ({"k": "new"}, {}, None)


def test_long_text_leaves_with_the_last_stream_that_holds_it(storage):
    fill(storage)
    text = "строка\n" * 5000
    with storage.writing() as group:
        sha256 = group.keep("a", text)
        own = group.keep("a", "own")
        assert group.keep("b", text) == group.keep("b", text) == sha256
        group.drop("a")
        assert (group.text(sha256), group.text(own)) == (text, None)
        assert [body["n"] for body in group.records()] == [3]
        group.append("b", {}, {"n": 4})
        group.drop("b")
        assert (group.text(sha256), group.records()) == (None, [])


def test_exception_inside_a_group_leaves_nothing_of_it(storage):
    fill(storage)
    with pytest.raises(KeyError), storage.writing() as group:
        group.put("s", "k", 1)
        group.keep("a", "text")
        group.drop("a")
        raise KeyError
    with storage.reading() as group:
        assert (len(group.records("a")), group.values("s")) == (3, {})


def test_reading_group_sees_one_state(storage):
    fill(storage)
    with storage.reading() as group:
        before = group.records()
        with storage.writing() as other:
            other.append("a", {}, {"n": 4})
        assert group.records() == before
    with storage.reading() as group:
        assert len(group.records()) == len(before) + 1


WRITE = """\
for number in range(int(sys.argv[3])):
    with storage.writing() as group:
        group.put("count", "all", (group.value("count", "all") or 0) + 1)
        for part in range(2):
            group.append(sys.argv[2], {"type": "t"}, [sys.argv[2], number, part])
"""


def test_processes_that_write_at_once_lose_nothing(adapter, directory, storage):
    each, processes = 25, 6
    finished([process(adapter, directory, WRITE, name, each) for name in range(processes)])
    with storage.reading() as group:
        found = group.records()
        assert group.value("count", "all") == each * processes
        assert len(found) == each * processes * 2
        assert found[::2] == [[name, number, 0] for name, number, _ in found[1::2]]
        for name in map(str, range(processes)):
            assert group.records(name) == [body for body in found if body[0] == name]
            assert [body[1] for body in group.records(name)[::2]] == list(range(each))


BREAK = """\
with storage.writing() as group:
    group.append("a", {}, {"n": "lost"})
    group.keep("a", "lost" * 100000)
    print("ready", flush=True)
    time.sleep(60)
"""


def test_killed_process_leaves_neither_a_half_of_a_group_nor_a_lock(adapter, directory, storage):
    fill(storage)
    broken = process(adapter, directory, BREAK)
    assert broken.stdout.readline() == "ready\n"
    broken.send_signal(signal.SIGKILL)
    broken.communicate()
    started = time.monotonic()
    fill(storage)
    assert time.monotonic() - started < 5
    with storage.reading() as group:
        assert [body["n"] for body in group.records()] == [0, 1, 2, 3] * 2


def test_group_waits_for_another_one_no_longer_than_the_limit(adapter, directory, storage):
    patient = adapter[1](directory, print, wait=0.2)
    with storage.writing() as group:
        group.put("s", "k", 1)
        started = time.monotonic()
        with pytest.raises(StorageError), patient.writing():
            pass
        assert 0.1 < time.monotonic() - started < 5
    with patient.writing() as group:
        assert group.value("s", "k") == 1


def test_errors_are_the_ones_of_the_contract(adapter, directory, storage, tmp_path):
    fill(storage)
    for file in directory.iterdir():
        file.write_bytes(b"not a storage " * 100)
    with pytest.raises(StorageError), storage.reading() as group:
        group.records()
    (tmp_path / "file").write_text("", encoding="utf-8")
    with pytest.raises(StorageError), adapter[1](tmp_path / "file" / "state", print).writing():
        pass


def test_data_of_another_format_go_to_a_copy_that_nothing_replaces(adapter, directory, storage, aside, monkeypatch):
    module, _ = adapter
    own = module.FORMAT
    for number in range(2):
        monkeypatch.setattr(module, "FORMAT", own + 1)
        fill(storage)
        monkeypatch.setattr(module, "FORMAT", own)
        with storage.reading() as group:
            assert group.records() == []
        assert len(aside) == number * 2 + 1
    copies = [copy for _, copy in aside]
    assert len(set(copies)) == 3 and all(copy.is_file() for copy in copies)
    assert [str(own + 1) in copy.name for copy in copies] == [True, False, True]
    size = storage.size()
    storage.discard_copies()
    assert storage.size() < size
    assert not any(copy.exists() for copy in copies)


def test_processes_that_meet_another_format_at_once_make_one_copy(adapter, directory, storage, monkeypatch):
    module, _ = adapter
    own = module.FORMAT
    monkeypatch.setattr(module, "FORMAT", own + 1)
    fill(storage)
    outputs = finished([process(adapter, directory, WRITE, name, 3) for name in range(6)])
    assert sorted(map(bool, outputs)) == [False] * 5 + [True]
    monkeypatch.setattr(module, "FORMAT", own)
    with storage.reading() as group:
        assert group.value("count", "all") == 18


def test_removed_data_give_their_space_back(storage, directory):
    assert storage.size() == 0 and not directory.exists()
    with storage.writing() as group:
        group.keep("a", "x" * 3_000_000)
    full = storage.size()
    with storage.writing() as group:
        group.drop("a")
    storage.compact()
    assert storage.size() < full - 2_000_000


def test_copy_of_the_directory_has_everything_written(adapter, directory, storage, tmp_path):
    fill(storage)
    killed = process(adapter, directory, WRITE + "os.kill(os.getpid(), signal.SIGKILL)", "k", 5)
    killed.communicate()
    shutil.copytree(directory, tmp_path / "copy")
    with adapter[1](tmp_path / "copy", print).reading() as group:
        assert len(group.records()) == 14
