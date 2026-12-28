"""Transcripts of the built-in agents in the common form."""

import json
from pathlib import Path

import pytest

from tests.modules.agents.extensions.conftest import SESSION

T = "2026-12-27T00:30:{}Z".format


def told(built, session=SESSION, **env):
    result = built.call("transcript", {"session": session}, **env)
    assert result.code == 0, result.err
    return json.loads(result.out)["data"]


def write(path, *rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows) + "{cut", encoding="utf-8")


def said(time, name, content, tokens=0, **fields):
    """Row of an assistant message of Claude Code."""
    usage = {"input_tokens": tokens, "output_tokens": 1, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 2}
    return {"type": "assistant", "timestamp": T(time), "message": {
        "id": name, "role": "assistant", "model": "claude-sonnet-5-6", "content": [content], "usage": usage}, **fields}


def uses(name, tool, **given):
    return {"type": "tool_use", "id": name, "name": tool, "input": given}


def got(time, name, text, result=None, failed=False, **fields):
    """Row of a tool result of Claude Code."""
    block = {"type": "tool_result", "tool_use_id": name, "content": text, "is_error": failed}
    return {"type": "user", "timestamp": T(time), "message": {"role": "user", "content": [block]}, "toolUseResult": result, **fields}


@pytest.mark.parametrize("dialect", ["claude-code"], indirect=True)
def test_claude_code_session(built):
    place = built.machine.home / ".claude/projects/-tmp-repo"
    done = {"status": "completed", "agentId": "a1"}
    write(place / f"{SESSION}.jsonl",
          {"type": "queue-operation", "timestamp": T("40.000")},
          said("41.000", "m1", {"type": "text", "text": "Working"}, 10),
          said("41.100", "m1", uses("t1", "Bash", command="make test"), 10),   # один ответ модели - несколько строк
          got("41.200", "t1", "Exit code 2\nfailed", "Error: Exit code 2\nfailed", True),
          said("42.000", "m2", uses("t2", "Bash", command="make lint"), 10),
          got("42.100", "t2", "ok", {"stdout": "ok", "stderr": ""}),
          said("43.000", "m3", uses("t3", "Edit", file_path="/repo/a.txt", old_string="a", new_string="b")),
          said("43.500", "m6", uses("t6", "Edit", file_path="/repo/b.txt", old_string="a", new_string="b")),
          got("43.600", "t6", "PreToolUse:Edit hook error", "Error: PreToolUse:Edit hook error", True),   # отказ хука
          said("44.000", "m4", uses("t4", "Agent", prompt="Go")),
          got("49.000", "t4", "done", done))
    side = {"isSidechain": True}
    write(place / SESSION / "subagents/agent-a1.jsonl",
          {"type": "user", "timestamp": T("45.000"), "message": {"role": "user", "content": "Go"}, "agentId": "a1", **side},
          said("46.000", "m5", uses("t5", "Bash", command="ls"), 100, agentId="a1", **side),
          got("47.000", "t5", "", agentId="a1", **side))
    write(place / SESSION / "subagents/agent-a2.jsonl",
          {"type": "user", "timestamp": T("48.000"), "message": {"role": "user", "content": "Go"}, "agentId": "a2", **side})
    data = told(built)
    assert told(built, "", CLAUDE_CODE_SESSION_ID=SESSION) == data   # сессия без хуков
    calls = {(call["tool"], call["input"].get("command") or call["input"].get("path"), call.get("exitCode"), call.get("subagent"), call["time"])
             for call in data["calls"]}
    assert calls == {("Bash", "make test", 2, None, T("41.100")), ("Bash", "make lint", 0, None, T("42.000")),
                     ("edit", "/repo/a.txt", None, None, T("43.000")), ("Agent", None, None, None, T("44.000")),
                     ("Bash", "ls", None, "a1", T("46.000"))}
    assert data["subagents"] == [{"id": "a1", "start": T("45.000"), "end": T("47.000")}, {"id": "a2", "start": T("48.000")}]
    assert data["model"] == "claude-sonnet-5-6"
    assert data["usage"] == {"inputTokens": 120, "outputTokens": 6, "cacheTokens": 30}


@pytest.mark.parametrize("dialect", ["codex"], indirect=True)
def test_codex_session(built):
    def item(time, **fields):
        return {"timestamp": T(time), "type": "event_msg", "payload": {"type": "item_completed", "item": fields}}

    def spent(total):
        return {"timestamp": T("46.000"), "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
            "input_tokens": total, "cached_input_tokens": 4, "output_tokens": 5, "reasoning_output_tokens": 1}}}}

    built.rollout(
        {"timestamp": T("40.000"), "type": "turn_context", "payload": {"model": "gpt-5.1-codex"}},
        item("41.000", type="UserMessage", id="u1", content=[]),
        item("42.000", type="CommandExecution", id="c1", command=["/bin/bash", "-lc", "make test"], exit_code=2, status="failed"),
        spent(10),
        item("43.000", type="FileChange", id="c2", status="completed", changes={"/repo/a.txt": {"type": "add"}, "/repo/b.txt": {"type": "update"}}),
        item("44.000", type="FileChange", id="c3", status="declined", changes={"/repo/c.txt": {"type": "add"}}),
        spent(30))
    data = told(built)
    assert [(call["tool"], call["input"], call.get("exitCode"), call["time"]) for call in data["calls"]] == [
        ("Bash", {"command": "make test"}, 2, T("42.000")),
        ("edit", {"path": "/repo/a.txt"}, None, T("43.000")), ("edit", {"path": "/repo/b.txt"}, None, T("43.000"))]
    assert data["subagents"] == [] and data["model"] == "gpt-5.1-codex"
    assert data["usage"] == {"inputTokens": 26, "outputTokens": 5, "cacheTokens": 4}


# Пустой ответ означал бы, что сессия ничего не делала.
def test_session_the_agent_knows_nothing_about_is_a_failure(built):
    result = built.call("transcript", {"session": "no-such-session"})
    assert (result.code, json.loads(result.out)["status"]) == (1, "failure")


@pytest.mark.parametrize("dialect", ["claude-code", "codex"], indirect=True)
def test_damaged_transcript_is_an_error(built):
    path = built.machine.home / f".claude/projects/-tmp-repo/{SESSION}.jsonl" if built.dialect.name == "claude-code" else Path(built.rollout())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"type": "session_meta", "payload": {}}\n{cut\n{"type": "session_meta", "payload": {}}\n', encoding="utf-8")
    assert built.call("transcript", {"session": SESSION}).refused(3)


# Правку координатора у Cursor держит хук, а сверить ее после шага нечем.
@pytest.mark.parametrize("dialect", ["cursor"], indirect=True)
def test_parallel_step_of_cursor_is_accepted_next_to_another_agent(session):
    session.config({"agents": ["cursor", "claude-code"]})
    session.commit("two agents")
    assert session.ah("sync").code == 0
    session.leads("agents/parallel", parallel="2")
    given = {"parent_conversation_id": SESSION, "subagent_id": "a", "subagent_type": "Explore"}
    assert session.report(session.attempt()).code == 1
    for event in ("subagentStart", "subagentStop"):
        session.send(event, given)
    assert session.report(session.attempt()).code == 0
    assert session.events("engine/agent.report.accepted")
