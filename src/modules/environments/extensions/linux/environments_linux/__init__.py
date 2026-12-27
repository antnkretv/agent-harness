"""Code of the extension environments.linux."""

import json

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
    output = secrets.mask(answer["output"] if answer["exitCode"] or i["tool"] == "workload_logs" else _masked(answer["output"]))
    return {"status": "success", "data": {**answer, "output": pages.first(output)}}


# В JSON перевод строки записан как \n, и ключ SSH целиком там не найти.
def _masked(text: str) -> str:
    """Masks strings inside a JSON answer."""
    return json.dumps(json.loads(text, object_hook=lambda found: {
        key: secrets.mask(value) if isinstance(value, str) else value for key, value in found.items()}), ensure_ascii=False)
