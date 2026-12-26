"""observability.servers: the telemetry server of the module."""

from typing import Any

from core.api import ActionResult, config
from core.api.types import Empty


def servers(i: Empty) -> ActionResult[dict[str, Any]]:
    sources = config.extensions("observability").values()
    if not sources:
        return {"status": "success", "data": {}}
    secrets = {setting["env"] for source in sources for setting in source.get("settings", {}).values() if setting.get("secret")}
    server = {"kind": "mcp", "run": "ah observability serve", "env": sorted(secrets)}
    return {"status": "success", "data": {"observability": server}}
