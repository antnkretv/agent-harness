"""cicd.sync of GitLab CI: ah-run.yml by the triggers rows and what they need at the server."""

import hashlib

from core.api import ActionResult, Finding, SyncIn, SyncOut, SyncRecord
from core.api.types import ApiError

from ..api import client, setup
from ..files import entry, project, runs
from ..messages import msg

_RULE = "cicd.gitlab-ci/sync"


# ah sync запускает и разработчик без токена. Чего нет на сервере, ему скажет ah doctor.
def sync(i: SyncIn) -> ActionResult[SyncOut]:
    text = None if i["remove"] else runs.text()
    file = project.root() / runs.RUN_FILE
    if text is None:
        dropped = file.exists()
        file.unlink(missing_ok=True)
        # С --remove файл убирает один разработчик, вебхук и расписание нужны команде.
        return {"status": "success", "data": {"records": [], "findings": [] if i["remove"] else _dropped(dropped)}}
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode())
    record: SyncRecord = {"kind": "file", "path": runs.RUN_FILE, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    findings: list[Finding] = [] if entry.includes_runs() else [{
        "ruleId": _RULE, "level": "note", "message": {"text": msg("gitlab_include_missing", entry.include())}, "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": project.FILE}}}]}]
    findings += _served()
    return {"status": "success", "data": {"records": [record], "findings": findings}}


# Повторяется при каждом ah sync, пока на сервере что-то осталось.
def _dropped(now: bool) -> list[Finding]:
    """Takes away what the rows of the project had at the server."""
    if client.token():
        try:
            if setup.on_base():
                return [_found(cause) for cause in setup.clean(setup.spare())]
        except client.Denied as error:
            # Без снятых строк проекту от сервера ничего не нужно, и токен в нем бывает без прав.
            return [_found(str(error))] if now else []
        except ApiError as error:
            return [_found(str(error))]
    return [_found(msg("gitlab_left_later", client.TOKEN))] if now else []


def _served() -> list[Finding]:
    """Brings the server to the rows and returns what it refused."""
    return [_found(cause) for cause in setup.ensure()] if client.token() else []


def _found(text: str) -> Finding:
    return {"ruleId": _RULE, "message": {"text": text}}
