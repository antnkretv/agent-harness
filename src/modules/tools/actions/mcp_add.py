"""tools.mcp-add: writes a server to the files of agents."""

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..servers import declared, records
from ..types import McpAddIn, McpAddOut


# Файл, который не поправить, отклоняет вызов до первой правки.
def mcp_add(i: McpAddIn) -> ActionResult[McpAddOut]:
    declared.mcp(i["name"])
    files = records.agent_files()
    if not files:
        raise ApiError(msg("agent_no_mcp"))
    for file in files:
        file.with_server(i["name"])
    for file in files:
        file.add(i["name"])
    return {"status": "success", "data": {"files": [str(file.path) for file in files]}}
