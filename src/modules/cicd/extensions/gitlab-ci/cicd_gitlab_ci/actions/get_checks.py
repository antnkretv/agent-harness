"""cicd.get-checks of GitLab CI: jobs of the project on a commit."""

from typing import Any, Literal

from core.api import ActionResult
from core.api.types import ApiError

from modules.cicd.types import CheckJob, GetChecksIn, GetChecksOut

from ..api import client
from ..api.wait import until
from ..messages import msg

_State = Literal["success", "failure", "pending"]
_ENDED: dict[str, _State] = {"success": "success", "skipped": "success", "failed": "failure", "canceled": "failure", "canceling": "failure"}
_OURS = ("trigger", "api", "schedule", "web")   # запуски строк, а не проверка коммита


def get_checks(i: GetChecksIn) -> ActionResult[GetChecksOut]:
    seconds = i.get("wait", 0)
    found = until(lambda out: out["state"] != "pending" and bool(out["jobs"]), lambda: _now(i["headSha"]), seconds)
    if seconds and found["state"] == "pending":
        raise ApiError(msg("gitlab_checks_late", i["headSha"], seconds))
    return {"status": "success", "data": found}


def _now(sha: str) -> GetChecksOut:
    pipeline = _pipeline(sha)
    if pipeline is None:
        return {"state": "success", "jobs": []}
    # Сразу после push у MR стоит pipeline прежнего коммита, а pipeline слияния идет на своем коммите с головой среди родителей.
    if pipeline["sha"] != sha and sha not in client.get(f"repository/commits/{pipeline['sha']}")["parent_ids"]:
        return {"state": "pending", "jobs": []}
    jobs = [_job(item) for item in client.items(f"pipelines/{pipeline['id']}/jobs")]
    states = {job["state"] for job in jobs}
    # Дочерних pipeline и негодного файла среди заданий нет, их итог знает сам pipeline.
    whole = _ENDED.get(pipeline["status"], "pending")
    if whole != "success" and whole not in states:
        jobs.append({"name": "pipeline", "state": whole, "url": pipeline["web_url"]})
        states.add(whole)
    state: _State = "failure" if "failure" in states else "pending" if "pending" in states else "success"
    return {"state": state, "jobs": jobs}


# Pipeline MR идет на коммите слияния, и по голове ветки его не найти.
def _pipeline(sha: str) -> Any:
    """Returns the last pipeline that checks a commit."""
    for change in client.items(f"repository/commits/{sha}/merge_requests"):
        if change["state"] == "opened" and change["sha"] == sha:
            if head := client.get(f"merge_requests/{change['iid']}").get("head_pipeline"):
                return head
    return next((item for item in client.items("pipelines", sha=sha, order_by="id", sort="desc") if item["source"] not in _OURS), None)


# Ручное и необязательное задание мержу не мешает.
def _job(item: Any) -> CheckJob:
    free = item.get("allow_failure") and item["status"] in ("failed", "canceled", "manual")
    return {"name": item["name"], "state": "success" if free else _ENDED.get(item["status"], "pending"), "url": item["web_url"]}
