"""cicd.get-job of GitLab CI: the outcome of a job."""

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
        raise ApiError(msg("gitlab_job_late", i["id"], seconds))
    return {"status": "success", "data": found}


# Пропущенное задание работы не сделало.
def _now(job: str) -> GetJobOut:
    found = client.get(f"jobs/{job}")
    if found["status"] == "success":
        return {"state": "success", "url": found["web_url"]}
    return {"state": "failure" if found["status"] in ("failed", "canceled", "skipped") else "pending", "url": found["web_url"]}
