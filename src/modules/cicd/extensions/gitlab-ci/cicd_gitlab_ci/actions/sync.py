"""cicd.sync of GitLab CI: ah-run.yml by the triggers rows and what they need at the server."""

import hashlib

from core.api import ActionResult, Finding, SyncIn, SyncOut, SyncRecord

from ..api import client, setup
from ..files import entry, project, runs
from ..messages import msg

_RULE = "cicd.gitlab-ci/sync"


# ah sync запускает и разработчик без токена. О расписании и защите веток ему скажет ah doctor, вебхук он не проверяет.
def sync(i: SyncIn) -> ActionResult[SyncOut]:
    text = None if i["remove"] else runs.text()
    file = project.root() / runs.RUN_FILE
    if text is None:
        file.unlink(missing_ok=True)
        return {"status": "success", "data": {"records": [], "findings": []}}
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode())
    record: SyncRecord = {"kind": "file", "path": runs.RUN_FILE, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    findings: list[Finding] = [] if entry.includes_runs() else [{
        "ruleId": _RULE, "message": {"text": msg("gitlab_include_missing", entry.include())}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": project.FILE}}}]}]
    if client.token():
        findings += [{"ruleId": _RULE, "message": {"text": cause}} for cause in setup.ensure()]
    return {"status": "success", "data": {"records": [record], "findings": findings}}
