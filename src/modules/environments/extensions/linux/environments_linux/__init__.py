"""Code of the extension environments.linux."""

from core.api import ActionResult, config, secrets
from core.api.types import ApiError
from modules.environments.types import ExecIn, ExecOut

from .messages import msg
from .stand import pages, ssh


def exec(i: ExecIn) -> ActionResult[ExecOut]:
    if i["tool"] == "read_result":
        return {"status": "success", "data": {"output": pages.following(i["args"]), "exitCode": 0}}
    if config.get("environments").get(i["name"], {}).get("use") != "linux":
        raise ApiError(msg("environment_not_linux", i["name"]))
    answer = ssh.ask(i["name"], i["tool"], i["args"])
    # Маска ищет значение целиком, поэтому стоит до деления на части.
    return {"status": "success", "data": {**answer, "output": pages.first(secrets.mask(answer["output"]))}}
