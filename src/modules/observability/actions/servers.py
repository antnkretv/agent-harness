"""observability.servers: the telemetry server of the module."""

from typing import Any

from core.api import ActionResult, config
from core.api.types import Empty


def servers(i: Empty) -> ActionResult[dict[str, Any]]:
    if not config.extensions("observability"):
        return {"status": "success", "data": {}}
    return {"status": "success", "data": {"observability": {"kind": "mcp", "run": "ah observability serve"}}}
