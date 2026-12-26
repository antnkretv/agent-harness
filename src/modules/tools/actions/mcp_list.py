"""tools.mcp-list: declared servers and the agents that have them."""

from core.api import ActionResult
from core.api.types import Empty

from ..servers import declared, records
from ..types import McpListOut


# Негодную запись и источник без ответа называет ah doctor.
def mcp_list(i: Empty) -> ActionResult[McpListOut]:
    files = records.agent_files()
    return {"status": "success", "data": {"servers": [
        {"name": name, "kind": server["kind"], "source": source, "agents": [file.agent for file in files if file.has(name)],
         "roles": server.get("roles", [])} for name, (source, server) in declared.collect()[0].items()]}}
