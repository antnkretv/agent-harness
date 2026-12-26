"""cicd.run-job of GitLab CI: starts a pipeline and its job."""

from core.api import ActionResult
from core.api.types import ApiError

from modules.cicd.types import RunJobIn, RunJobOut

from ..api import client, pipelines
from ..messages import msg


# Окружение protection называет само задание проекта ключом environment: снаружи GitLab его не принимает.
def run_job(i: RunJobIn) -> ActionResult[RunJobOut]:
    pipeline = pipelines.start(i["ref"], {"inputs": i["inputs"]})
    job = next((item for item in client.items(f"pipelines/{pipeline['id']}/jobs") if item["name"] == i["job"]), None)
    if job is None:
        raise ApiError(msg("gitlab_job_absent", pipeline["web_url"], i["job"]))
    if job["status"] == "manual":
        client.answer("POST", f"jobs/{job['id']}/play")
    return {"status": "success", "data": {"id": str(job["id"]), "url": job["web_url"]}}
