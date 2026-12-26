"""stack.servers: language servers of the enabled stacks."""

from typing import Any

from core.api import ActionResult, config
from core.api.types import Empty


def servers(i: Empty) -> ActionResult[dict[str, Any]]:
    found: dict[str, Any] = {}
    for declared in config.extensions("stack").values():
        found.update(declared.get("capabilities", {}).get("servers", {}))
    return {"status": "success", "data": found}
