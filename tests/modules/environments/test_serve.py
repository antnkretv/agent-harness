"""environments.servers and ah environments serve: the read-only MCP server of an environment."""

import json
import shlex

READ = {"repository_read", "telemetry_read", "stand_status", "workload_logs", "read_result"}
QUERY = {"signal": "logs", "op": "query", "expr": "{app=\"x\"}", "start": "2026-12-26T00:00:00Z", "end": "2026-12-26T01:00:00Z"}


def session(stand, *requests):
    """Results of requests to the server, which works until its stdin ends."""
    lines = [{"jsonrpc": "2.0", "method": "notifications/initialized"},
             *({"jsonrpc": "2.0", "id": number, "method": method, "params": params} for number, (method, params) in enumerate(requests))]
    _, *command = shlex.split(stand.done("servers")["ssh-demo"]["run"])
    result = stand.ah(*command, input="".join(f"{json.dumps(line)}\n" for line in lines))
    assert result.code == 0, result.err
    answers = {answer["id"]: answer for answer in map(json.loads, result.lines())}
    assert len(answers) == len(requests)
    return [answers[number] for number in range(len(requests))]


def tool(name, **arguments):
    return "tools/call", {"name": name, "arguments": arguments}


def test_servers_lists_environments_whose_access_has_a_server(stand):
    stand.config({"environments": {"demo": {"path": str(stand.fake("environments.fake"))}, "site": {"use": "web"}}})
    servers = stand.done("servers")
    assert {name: server["kind"] for name, server in servers.items()} == {"ssh-demo": "mcp"}


def test_server_offers_only_reading(stand):
    hello, listed = session(stand, ("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}}), ("tools/list", {}))
    assert hello["result"]["protocolVersion"] == "2025-06-18" and "tools" in hello["result"]["capabilities"]
    tools = listed["result"]["tools"]
    assert {item["name"] for item in tools} == READ
    assert all(item["annotations"]["readOnlyHint"] for item in tools)


def test_tool_reads_the_host_through_the_access_extension_of_the_environment(stand):
    stand.config({"environments": {name: {"path": str(stand.fake(f"environments.{use}"))} for name, use in (("prod", "other"), ("demo", "fake"))}})
    stand.reply("environments.fake", "exec", {"status": "success", "data": {"output": "up 3 days", "exitCode": 0}})
    [answer] = session(stand, tool("stand_status", section="host_status"))
    assert answer["result"]["content"] == [{"type": "text", "text": "up 3 days"}] and not answer["result"].get("isError")
    [request] = stand.requests("environments.fake", "exec")
    assert request["input"] == {"name": "demo", "tool": "stand_status", "args": {"section": "host_status"}}


def test_failed_read_is_an_error_of_the_tool_and_the_server_goes_on(stand):
    stand.reply("environments.fake", "exec", {"status": "success", "data": {"output": "no container", "exitCode": 1}})
    failed, unknown, telemetry, alive = session(
        stand, tool("workload_logs", kind="docker", target="x"), tool("restart"), tool("telemetry_read", **QUERY), ("ping", {}))
    assert failed["result"]["isError"] and "no container" in failed["result"]["content"][0]["text"]
    assert "error" in unknown
    assert telemetry["result"]["isError"]   # observability не подключен
    assert alive["result"] == {}


def test_telemetry_comes_from_the_source_of_its_signal(stand):
    stand.config({"environments": {"demo": {"path": str(stand.fake("environments.fake"))}},
                  "observability": [{"path": str(stand.fake(f"observability.{name}"))} for name in ("metrics", "logs")]})
    stand.reply("observability.logs", "query", {"status": "success", "data": {"result": {"lines": ["boom"]}, "truncated": False}})
    [answer] = session(stand, tool("telemetry_read", **QUERY))
    assert "boom" in answer["result"]["content"][0]["text"] and not answer["result"].get("isError")
    [request] = stand.requests("observability.logs", "query")
    assert request["input"] == QUERY
