"""environments.deploy: puts a commit on an environment by its CI job or command."""

import os
from collections.abc import Mapping
from typing import Any

from core.api import ActionResult, call

from ..messages import msg
from ..stand import commits, settings
from ..types import DeployIn, DeployOut


def deploy(i: DeployIn) -> ActionResult[DeployOut]:
    name, ref = i["name"], i["ref"]
    found = settings.environment(name, ref)
    if refusal := settings.obstacles(found, i["mode"]):
        return refusal
    sha = i.get("sha") or commits.at_origin(ref)
    data: DeployOut = {"url": found["url"]}
    inputs = {"mode": i["mode"], "version": i.get("version", ""), "sha": sha, "slug": settings.slug(ref)}
    way: Mapping[str, Any] = found["deploy"]
    if "job" in way:
        protection = {"protection": found["protection"]} if "protection" in found else {}
        started = call("cicd.run-job", {"job": way["job"], "ref": ref, "inputs": inputs, **protection})
        if started["status"] != "success":
            return started
        data["job"] = started["data"]["id"]
        return {"status": "success", "data": data}
    given = {f"AH_{key.upper()}": value for key, value in {**inputs, "ref": ref}.items()}
    done = commits.run(way["run"], env={**os.environ, **given})
    if done["exitCode"]:
        return settings.failure(msg("deploy_failed", name, done["exitCode"], commits.tail(done)))
    return {"status": "success", "data": data}
