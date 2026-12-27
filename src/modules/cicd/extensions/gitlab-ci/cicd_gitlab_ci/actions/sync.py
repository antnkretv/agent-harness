"""cicd.sync of GitLab CI: ah-run.yml by the triggers rows and what they need at the server."""

import hashlib

from core.api import ActionResult, Finding, SyncIn, SyncOut, SyncRecord

from ..api import client, setup
from ..files import entry, project, runs
from ..messages import msg

_RULE = "cicd.gitlab-ci/sync"


# ah sync запускает и разработчик без токена. Чего нет на сервере, ему скажет ah doctor.
def sync(i: SyncIn) -> ActionResult[SyncOut]:
    text = None if i["remove"] else runs.text()
    file = project.root() / runs.RUN_FILE
    if text is None:
        # Со снятием строк уходит и то, что они завели на сервере. С --remove файл убирает один разработчик, команде сервер нужен.
        left = _served() if file.exists() and not i["remove"] else []
        file.unlink(missing_ok=True)
        return {"status": "success", "data": {"records": [], "findings": left}}
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode())
    record: SyncRecord = {"kind": "file", "path": runs.RUN_FILE, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    findings: list[Finding] = [] if entry.includes_runs() else [{
        "ruleId": _RULE, "message": {"text": msg("gitlab_include_missing", entry.include())}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": project.FILE}}}]}]
    findings += _served()
    return {"status": "success", "data": {"records": [record], "findings": findings}}


def _served() -> list[Finding]:
    """Brings the server to the rows and returns what it refused."""
    return [{"ruleId": _RULE, "message": {"text": cause}} for cause in setup.ensure()] if client.token() else []
