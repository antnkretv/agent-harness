"""cicd.sync of GitHub Actions: ah-run.yml by the triggers rows."""

import hashlib

from core.api import ActionResult, SyncIn, SyncOut, SyncRecord

from ..events.payload import RUN_FILE
from ..files import project, runs


def sync(i: SyncIn) -> ActionResult[SyncOut]:
    text = None if i["remove"] else runs.text()
    file = project.root() / RUN_FILE
    records: list[SyncRecord] = []
    if text is None:
        file.unlink(missing_ok=True)
    else:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text.encode())
        records.append({"kind": "file", "path": RUN_FILE, "sha256": hashlib.sha256(text.encode()).hexdigest()})
    return {"status": "success", "data": {"records": records, "findings": []}}
