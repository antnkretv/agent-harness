"""cicd.context of GitLab CI: the event of the job, its MR and trust."""

import os

from core.api import ActionResult, config
from core.api.types import Empty

from modules.cicd.types import JobContext

from ..events import hook, job


def context(i: Empty) -> ActionResult[JobContext]:
    env = os.environ
    data: JobContext = {"job": env.get("CI_JOB_NAME", ""), "trusted": job.trusted(), "labels": [],
                        "base": config.get("base") or env.get("CI_DEFAULT_BRANCH", "")}
    if job.source() == "merge_request_event":
        data.update({"change": int(env["CI_MERGE_REQUEST_IID"]), "base": env["CI_MERGE_REQUEST_TARGET_BRANCH_NAME"],
                     "headSha": env.get("CI_MERGE_REQUEST_SOURCE_BRANCH_SHA") or env["CI_COMMIT_SHA"],
                     "labels": [label for label in env.get("CI_MERGE_REQUEST_LABELS", "").split(",") if label]})
        return {"status": "success", "data": data}
    payload = job.hook()
    hook.context(payload, data)
    if found := job.event(payload):
        data["event"] = found
    return {"status": "success", "data": data}
