"""cicd.get-checks of GitHub Actions: jobs of the project on a commit."""

from collections.abc import Mapping
from typing import Any, Literal

from core.api import ActionResult
from core.api.types import ApiError

from modules.cicd.types import CheckJob, GetChecksIn, GetChecksOut

from ..api import client
from ..api.wait import until
from ..events.payload import RUN_FILE
from ..messages import msg

_State = Literal["success", "failure", "pending"]


def get_checks(i: GetChecksIn) -> ActionResult[GetChecksOut]:
    seconds = i.get("wait", 0)
    found = until(lambda out: out["state"] != "pending" and bool(out["jobs"]), lambda: _now(i["headSha"]), seconds)
    if seconds and found["state"] == "pending":
        raise ApiError(msg("github_checks_late", i["headSha"], seconds))
    return {"status": "success", "data": found}


# Повтор и новое событие дают на том же коммите новое задание с прежним именем: считается последнее. Свои запуски
# комплекта - не проверка проекта.
def _now(sha: str) -> GetChecksOut:
    runs = {run["check_suite_id"]: run for run in client.items("actions/runs", "workflow_runs", head_sha=sha)}
    jobs: dict[tuple[Any, ...], CheckJob] = {}
    shown: dict[Any, set[str]] = {}
    for check in sorted(_checks(sha, runs), key=lambda item: int(item["id"])):
        suite = (check.get("check_suite") or {}).get("id")
        run = runs.get(suite, {})
        if not _own(run):
            place = (run.get("workflow_id") or (check.get("app") or {}).get("slug"), run.get("event"))
            job = jobs[(*place, check["name"])] = _job(check["name"], check["status"], check["conclusion"], check["html_url"])
            shown.setdefault(suite, set()).add(job["state"])
    last = {(run["workflow_id"], run["event"]): run for run in sorted(runs.values(), key=lambda item: int(item["id"])) if not _own(run)}
    for place, run in last.items():
        # Заданий, которые ждут других, и заданий негодного файла среди проверок нет.
        states = shown.get(run["check_suite_id"], set())
        if not states or run["status"] != "completed" and "pending" not in states:
            jobs[(*place, None)] = _job(run["name"], run["status"], run["conclusion"], run["html_url"])
    for status in client.items(f"commits/{sha}/status", "statuses"):
        state = status["state"]
        jobs["status", status["context"]] = _job(status["context"], "" if state == "pending" else "completed", state, status.get("target_url") or "")
    every = {job["state"] for job in jobs.values()}
    whole: _State = "failure" if "failure" in every else "pending" if "pending" in every else "success"
    return {"state": whole, "jobs": list(jobs.values())}


# Права на check-runs у fine-grained токена не бывает, а задания Actions он читает. Проверок сторонних приложений там нет.
def _checks(sha: str, runs: Mapping[Any, Any]) -> list[Any]:
    """Returns the check runs of a commit, only the jobs of GitHub Actions when the token cannot read them."""
    try:
        return list(client.items(f"commits/{sha}/check-runs", "check_runs"))
    except client.Refused as refused:
        if refused.status != 403:
            raise
    return [{**job, "check_suite": {"id": suite}} for suite, run in runs.items() if not _own(run)
            for job in client.items(f"actions/runs/{run['id']}/jobs", "jobs")]


def _own(run: Any) -> bool:
    return str(run.get("path", "")).partition("@")[0] == RUN_FILE


def _job(name: str, status: str, conclusion: str | None, url: str) -> CheckJob:
    state: _State = "pending"
    if status == "completed":
        state = "success" if conclusion in ("success", "neutral", "skipped") else "failure"
    return {"name": name, "state": state, "url": url}
