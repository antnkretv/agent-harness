"""observability.servers and the MCP server it names, on fake sources."""

import json
import shlex
import subprocess
from collections.abc import Mapping
from typing import Any

import pytest

from tests.conftest import Project, write_extension

CALLER = "agents.fake"
QUERY = {"op": "query", "signal": "metrics", "expr": "up", "start": "2026-12-26T10:00:00Z", "end": "2026-12-26T11:00:00Z"}


class Telemetry(Project):
    """Project with sources of the observability module."""

    def source(self, name: str, action: str, **manifest: Any) -> None:
        """Writes a fake source that implements an action."""
        write_extension(self.fake(f"observability.{name}"), {
            "id": f"observability.{name}", "implements": "observability", "run": "ext.py", "actions": [action],
            "settings": {"token": {"type": "string", "secret": True, "env": "TELEMETRY_TOKEN"}}, **manifest})

    def enable(self, *names: str) -> None:
        self.manifest(CALLER, requires=["observability.servers"])
        self.config({"observability": [{"path": str(self.fake(f"observability.{name}"))} for name in names]})

    def servers(self) -> dict[str, Any]:
        result = self.ah("call", "observability.servers", input="{}", env={"AH_EXTENSION": CALLER})
        assert result.code == 0, result.err
        found: dict[str, Any] = json.loads(result.out)["data"]
        return found

    def talk(self, *calls: tuple[str, Mapping[str, Any]], noise: str = "") -> list[dict[str, Any]]:
        """Replies of the server, started by its own command, to requests after the MCP handshake."""
        [server] = self.servers().values()
        start = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        messages = [{"id": 0, "method": "initialize", "params": start}, {"method": "notifications/initialized"},
                    *({"id": number, "method": method, "params": params} for number, (method, params) in enumerate(calls, 1))]
        shim = self.machine.home / "bin" / "ah"
        shim.write_text(f'#!/bin/sh\nexec {shlex.join(self.machine.command())} "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
        done = subprocess.run(server["run"], shell=True, cwd=self.root, env=self.machine.env(), text=True, capture_output=True,
                              input=noise + "".join(json.dumps({"jsonrpc": "2.0", **message}) + "\n" for message in messages), timeout=60)
        assert done.returncode == 0, done.stderr
        replies = [json.loads(line) for line in done.stdout.splitlines()]
        broken = [reply["error"]["code"] for reply in replies if reply["id"] is None]
        assert broken == ([-32700, -32600] if noise else [])
        replies = replies[len(broken):]
        assert [reply["id"] for reply in replies] == list(range(len(calls) + 1))
        return replies[1:]


@pytest.fixture
def telemetry(project: Project) -> Telemetry:
    found = Telemetry(project.root, project.machine)
    found.source("alarms", "alerts")
    found.source("metrics", "query", capabilities={"signal": "metrics"})
    return found


def test_servers_name_one_mcp_server_that_needs_no_environment(telemetry):
    telemetry.enable("alarms", "metrics")
    [server] = telemetry.servers().values()
    assert server["kind"] == "mcp" and "env" not in server


def test_no_server_without_sources(telemetry):
    telemetry.enable()
    assert telemetry.servers() == {}


def test_server_offers_only_what_the_sources_implement(telemetry):
    telemetry.enable("metrics")
    [reply] = telemetry.talk(("tools/list", {}), noise="not json\n5\n")
    assert [tool["name"] for tool in reply["result"]["tools"]] == ["query"]


def test_call_of_a_tool_returns_the_answer_of_the_source(telemetry):
    telemetry.enable("alarms", "metrics")
    answer = {"result": {"value": 1}, "truncated": False}
    telemetry.reply("observability.metrics", "query", {"status": "success", "data": answer})
    [reply] = telemetry.talk(("tools/call", {"name": "query", "arguments": QUERY}))
    assert json.loads(reply["result"]["content"][0]["text"]) == answer
    assert [request["input"] for request in telemetry.requests("observability.metrics", "query")] == [QUERY]


def test_failed_source_gives_a_tool_error_and_the_server_goes_on(telemetry):
    telemetry.enable("alarms", "metrics")
    telemetry.reply("observability.metrics", "query", {"status": "error", "cause": "source is down"})
    telemetry.reply("observability.alarms", "alerts", {"status": "success", "data": {"alerts": []}})
    failed, answered = telemetry.talk(("tools/call", {"name": "query", "arguments": QUERY}),
                                      ("tools/call", {"name": "alerts", "arguments": {}}))
    assert failed["result"]["isError"] and "source is down" in failed["result"]["content"][0]["text"]
    assert json.loads(answered["result"]["content"][0]["text"]) == {"alerts": []}


def test_query_goes_to_the_source_of_its_signal(telemetry):
    telemetry.source("logs", "query", capabilities={"signal": "logs"})
    telemetry.enable("metrics", "logs")
    telemetry.talk(("tools/call", {"name": "query", "arguments": {**QUERY, "signal": "logs"}}))
    assert [len(telemetry.requests(f"observability.{name}", "query")) for name in ("metrics", "logs")] == [0, 1]


def test_limit_below_one_row_is_refused_before_the_source(telemetry):
    telemetry.enable("metrics")
    [reply] = telemetry.talk(("tools/call", {"name": "query", "arguments": {**QUERY, "limit": 0}}))
    assert reply["result"]["isError"] and "limit" in reply["result"]["content"][0]["text"]
    assert not telemetry.requests("observability.metrics", "query")
