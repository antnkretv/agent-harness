"""MCP servers of ah tools are registered with the agent."""

from collections.abc import Iterator

from core.api import Finding

from ..messages import msg
from ..servers import declared, records


# Набор серверов у каждого разработчика свой, поэтому незаписанный сервер - совет.
def check() -> Iterator[Finding]:
    found, wrong = declared.collect()
    for text in wrong:
        yield {"ruleId": "tools/servers-registered", "message": {"text": text}}
    files = records.agent_files()
    for name, (_, server) in found.items():
        for file in files:
            if server["kind"] == "mcp" and not file.has(name):
                note: Finding = {"ruleId": "tools/servers-registered", "level": "note",
                                 "message": {"text": msg("server_unregistered", name, file.agent)},
                                 "properties": {"fix": f"ah tools mcp add {name}"}}
                if file.taken(name):   # эту запись команда не заменит
                    note = {**note, "message": {"text": msg("agent_record_foreign", file.path, name)}, "properties": {}}
                yield note
