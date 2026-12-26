"""tools.mcp-remove: removes a server from the files of agents."""

from core.api import ActionResult

from ..servers import records
from ..types import McpRemoveIn, McpRemoveOut


# Файл, который не поправить, отклоняет вызов до первой правки.
def mcp_remove(i: McpRemoveIn) -> ActionResult[McpRemoveOut]:
    files = [file for file in records.agent_files() if file.has(i["name"])]
    for file in files:
        file.without_server(i["name"])
    for file in files:
        file.remove(i["name"])
    return {"status": "success", "data": {"files": [str(file.path) for file in files]}}
