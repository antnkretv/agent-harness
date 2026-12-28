"""cicd.run-job of GitHub Actions: starts a workflow of the project."""

from core.api import ActionResult

from modules.cicd.types import RunJobIn, RunJobOut

from ..api import jobs


# Окружение protection называет само задание проекта ключом environment: снаружи GitHub его не принимает.
def run_job(i: RunJobIn) -> ActionResult[RunJobOut]:
    run = jobs.start(i["job"], i["ref"], i["inputs"])
    return {"status": "success", "data": {"id": str(run["workflow_run_id"]), "url": run["html_url"]}}
