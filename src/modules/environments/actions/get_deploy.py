"""environments.get-deploy: whether a deploy is over."""

import sys
import time

from core.api import ActionResult, call
from core.api.types import ApiError

from ..messages import msg
from ..stand import commits, settings
from ..types import GetDeployIn, GetDeployOut

_PAUSE = 5


def get_deploy(i: GetDeployIn) -> ActionResult[GetDeployOut]:
    end = time.monotonic() + i.get("wait", 0)
    if "job" in i:
        wait = {"wait": i["wait"]} if "wait" in i else {}
        told = call("cicd.get-job", {"id": i["job"], **wait})
        if told["status"] != "success":
            return told
        if told["data"]["state"] == "failure":
            return settings.failure(msg("deploy_job_failed", i["name"], told["data"]["url"]))
        if told["data"]["state"] == "pending":
            return _unfinished(i)
    if not settings.of(i["name"]).get("revision"):
        return {"status": "success", "data": {"state": "success"}}
    sha = i.get("sha") or commits.at_origin(i["ref"])
    warned = False
    while True:
        try:
            if commits.stands(i["name"], i["ref"], sha):
                return {"status": "success", "data": {"state": "success"}}
        except ApiError as error:   # после деплоя стенд может еще подниматься
            if time.monotonic() >= end:
                raise
            if not warned:
                print(f"ah: {' '.join(str(error).split())}", file=sys.stderr, flush=True)
                warned = True
        left = end - time.monotonic()
        if left <= 0:
            return _unfinished(i)
        time.sleep(min(_PAUSE, left))


def _unfinished(i: GetDeployIn) -> ActionResult[GetDeployOut]:
    if "wait" in i:
        raise ApiError(msg("deploy_late", i["name"], i["wait"]))
    return {"status": "success", "data": {"state": "pending"}}
