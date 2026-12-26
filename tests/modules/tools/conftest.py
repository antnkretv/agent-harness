"""Fixtures of the tools module: a project with a fake extension of servers, an MCP server and two fake agents."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, VERSION, Result, write_extension
from tests.engine.conftest import EngineProject, agent

# Отвечает на каждый запрос токеном из окружения и записывает, что до него дошло.
SERVER = """\
import json, os, sys

for line in sys.stdin:
    message = json.loads(line)
    with open(".fake/server.jsonl", "a", encoding="utf-8") as log:
        log.write(line)
    if "id" in message:
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": os.environ.get("SHOP_TOKEN")}), flush=True)
"""
RUN = f"{sys.executable} .fake-ext/server.py"
JSON_FILE, TOML_FILE = "~/.fake/mcp.json", "~/.other/config.toml"


def mcp(**fields: Any) -> dict[str, Any]:
    return {"kind": "mcp", "run": RUN, **fields}


LSP = {"kind": "lsp", "run": "pyls", "paths": ["**/*.py"]}


class ToolsProject(EngineProject):
    """Project with servers of the extension tools.fake and of the section tools."""

    def home(self, file: str) -> Path:
        """File of an agent in the home of the user."""
        return self.machine.home / file.removeprefix("~/")

    def agent_file(self, file: str, text: str) -> None:
        self.home(file).parent.mkdir(exist_ok=True)
        self.home(file).write_text(text, encoding="utf-8")

    def section(self, **servers: Any) -> None:
        """Declares servers in the section tools of the local config."""
        self.local_config({"tools": servers})

    def extension_gives(self, **servers: Any) -> None:
        """Sets the servers of tools.fake."""
        self.reply("tools.fake", "servers", {"status": "success", "data": servers})

    def module_gives(self, sleep: int = 0, **servers: Any) -> None:
        """Enables the module observability with a stub of its action servers, which answers after some seconds."""
        code = self.machine.cache / "kit" / VERSION / "modules" / "observability" / "actions" / "servers.py"
        code.parent.mkdir(exist_ok=True)
        code.write_text(f"import time\n\ndef servers(input):\n    time.sleep({sleep})\n    return {{'status': 'success', 'data': {servers!r}}}\n", encoding="utf-8")
        config = json.loads((self.root / ".ah/config.yaml").read_text(encoding="utf-8"))
        self.write(".ah/config.yaml", json.dumps({**config, "observability": []}))

    def mcp(self, *args: str, **kwargs: Any) -> Result:
        return self.ah("tools", "mcp", *args, **kwargs)

    def files(self, *args: str) -> list[str]:
        """Files of agents that a command which has to succeed names."""
        result = self.mcp(*args)
        assert result.code == 0, result.err
        found: list[str] = json.loads(result.out)["files"]
        return found

    def serve(self, name: str, *messages: Any, **env: str) -> list[dict[str, Any]]:
        """Answers of the proxy to the messages of an agent, by request id."""
        result = self.mcp("serve", name, input="".join(json.dumps(message) + "\n" for message in messages), env=env)
        assert result.code == 0, result.err
        return sorted((json.loads(line) for line in result.lines()), key=lambda answer: answer["id"] or 0)

    def reached(self) -> list[str]:
        """Methods that came to the server."""
        log = self.root / ".fake" / "server.jsonl"
        return [json.loads(line)["method"] for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


@pytest.fixture
def tools(project: EngineProject) -> ToolsProject:
    """Project with tools.fake and agents fake and other, whose user files take MCP servers in JSON and in TOML."""
    found = ToolsProject(project.root, project.machine)
    found.manifest("agents.fake", capabilities={"mcp": {"file": JSON_FILE, "key": "mcpServers"}})
    write_extension(found.fake("agents.other"), {**AGENTS_FAKE, "id": "agents.other", "capabilities": {
        **AGENTS_FAKE["capabilities"], "mcp": {"file": TOML_FILE, "key": "mcp_servers"}}})
    write_extension(found.fake("tools.fake"), {
        "id": "tools.fake", "implements": "tools", "run": "ext.py", "actions": ["servers"]})
    found.write(".ah/config.yaml", json.dumps({
        **found.base_config(), "tools": [{"path": str(found.fake("tools.fake"))}],
        "agents": [{"path": str(found.fake(name))} for name in ("agents.fake", "agents.other")]}))
    found.write(".fake-ext/server.py", SERVER)
    found.extension_gives()
    return found


@pytest.fixture
def step(tools: ToolsProject) -> ToolsProject:
    """The same project in a run on an agent step of the role developer."""
    tools.workflow("t-tools", {"main": [agent("t-tools.main/work")]})
    tools.start("t-tools")
    return tools
