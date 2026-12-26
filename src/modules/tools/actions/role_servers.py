"""tools.role-servers: MCP servers a role may use."""

from core.api import ActionResult
from engine.api.types import RoleServersIn

from ..servers import declared
from ..types import Server


def role_servers(i: RoleServersIn) -> ActionResult[dict[str, Server]]:
    return {"status": "success", "data": {name: server for name, (_, server) in declared.collect()[0].items()
                                          if server["kind"] == "mcp" and declared.allows(server, i["role"])}}
