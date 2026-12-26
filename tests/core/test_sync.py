"""ah sync: records of what modules wrote outside .ah/."""

import json

import pytest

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


# hub пишет файл вне .ah/.
@pytest.fixture
def syncing(project, cached):
    """Project whose release has the sync action."""
    module = json.loads((cached / "modules/hub/module.json").read_text(encoding="utf-8"))
    module["actions"]["sync"] = {"in": "SyncIn", "out": "SyncOut", "by": "module"}
    write_files(cached, {"modules/hub/module.json": module, "modules/hub/actions/sync.py": SYNC})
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


def test_releases_of_two_formats_keep_their_records_apart(syncing, cached):
    syncing.ah("sync")
    first = given(syncing.ah("sync"))
    [file] = [path for path in (cached / "core" / "storage").rglob("*.py") if "\nFORMAT = " in path.read_text(encoding="utf-8")]
    text = file.read_text(encoding="utf-8")
    file.write_text(text.replace("\nFORMAT = ", "\nFORMAT = 1"), encoding="utf-8")
    result = syncing.ah("sync")
    assert given(result) == {"remove": False, "previous": []}
    file.write_text(text, encoding="utf-8")
    assert given(syncing.ah("sync")) == first
