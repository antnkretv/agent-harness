"""cicd.get-job of GitHub Actions: the outcome of a run."""

from core.api import ActionResult
from core.api.types import ApiError

from modules.cicd.types import GetJobIn, GetJobOut

from ..api import client
from ..api.wait import until
from ..messages import msg


def get_job(i: GetJobIn) -> ActionResult[GetJobOut]:
    seconds = i.get("wait", 0)
    found = until(lambda out: out["state"] != "pending", lambda: _now(i["id"]), seconds)
    if seconds and found["state"] == "pending":
        raise ApiError(msg("github_job_late", i["id"], seconds))
    return {"status": "success", "data": found}


# Пропущенное задание работы не сделало.
def _now(run: str) -> GetJobOut:
    found = client.get(f"actions/runs/{run}")
    if found["status"] != "completed":
        return {"state": "pending", "url": found["html_url"]}
    return {"state": "success" if found["conclusion"] == "success" else "failure", "url": found["html_url"]}
