"""ah sync: records of what modules wrote outside .ah/. They work on any adapter of the storage."""

import json
import shutil
import subprocess

import pytest

from tests.core import file_storage
from tests.core.conftest import write_files

SYNC = """\
import json
import os
from pathlib import Path


def sync(input):
    path = Path.home() / f"laid-{os.getcwd().rpartition('/')[2]}"
    path.write_text("x", encoding="utf-8")
    records = [{"path": str(path), "kind": "file", "sha256": "0"}]
    found = [{"ruleId": "hub/sync", "message": {"text": json.dumps(input)}}]
    return {"status": "success", "data": {"records": records, "findings": found}}
"""
CHOICE = "from .database.storage import FORMAT, DatabaseStorage as open_storage"


@pytest.fixture(params=["database", "file"])
def syncing(request, project, cached):
    """Project whose release keeps the state of the machine by an adapter; hub writes a file outside of .ah/."""
    module = json.loads((cached / "modules/hub/module.json").read_text(encoding="utf-8"))
    module["actions"]["sync"] = {"in": "SyncIn", "out": "SyncOut", "by": "module", "description": "Lay out a file"}
    write_files(cached, {"modules/hub/module.json": module, "modules/hub/actions/sync.py": SYNC})
    if request.param == "file":
        chosen = cached / "core" / "storage"
        lines = (chosen / "__init__.py").read_text(encoding="utf-8").splitlines()
        assert lines.count(CHOICE) == 1
        lines[lines.index(CHOICE)] = "from .file import FORMAT, FileStorage as open_storage"
        write_files(chosen, {"__init__.py": "\n".join(lines)})
        shutil.copyfile(file_storage.__file__, chosen / "file.py")
        shutil.rmtree(chosen / "database")
    return project


def given(result):
    """Input the sync action got, as the finding of the action tells it."""
    assert result.code == 1, result.err
    return json.loads(result.out.partition(" ")[2])


def test_sync_remembers_what_it_wrote_until_it_is_removed(syncing):
    record = {"path": str(syncing.machine.home / "laid-repo"), "kind": "file", "sha256": "0"}
    assert given(syncing.ah("sync")) == {"remove": False, "previous": []}
    assert given(syncing.ah("sync")) == {"remove": False, "previous": [record]}
    assert given(syncing.ah("sync", "--remove")) == {"remove": True, "previous": [record]}
    assert given(syncing.ah("sync")) == {"remove": False, "previous": []}


def test_projects_that_sync_at_once_keep_their_records(syncing, tmp_path):
    roots = [tmp_path / f"repo-{number}" for number in range(6)]
    for root in roots:
        shutil.copytree(syncing.root, root)
    run = [subprocess.Popen(syncing.machine.command("sync"), cwd=root, env=syncing.machine.env(), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE) for root in roots]
    assert [(process.communicate()[1], process.returncode) for process in run] == [("", 1)] * len(roots)
    for root in roots:
        [record] = given(syncing.machine.ah("sync", cwd=root))["previous"]
        assert record["path"].endswith(f"laid-{root.name}")


def test_releases_of_two_formats_keep_their_records_apart(syncing, cached):
    syncing.ah("sync")
    first = given(syncing.ah("sync"))
    [file] = [path for path in (cached / "core" / "storage").rglob("*.py") if "\nFORMAT = " in path.read_text(encoding="utf-8")]
    text = file.read_text(encoding="utf-8")
    file.write_text(text.replace("\nFORMAT = ", "\nFORMAT = 1"), encoding="utf-8")
    result = syncing.ah("sync")
    assert given(result) == {"remove": False, "previous": []}
    [line] = result.err.splitlines()
    assert line.startswith("ah: ") and "starts empty" in line
    assert syncing.ah("sync").err == ""
    file.write_text(text, encoding="utf-8")
    result = syncing.ah("sync")
    assert (given(result), result.err) == (first, "")
