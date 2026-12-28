"""Hooks of the built-in agents: records in, decisions out."""

import pytest

from tests.engine.conftest import agent, begun
from tests.modules.agents.extensions.conftest import SESSION

only = pytest.mark.parametrize


def test_commands_of_the_session_are_written_with_their_exit_codes(session):
    run = session.leads()
    assert session.data("engine/session.bound") == [{"session": SESSION}]
    session.ran("make test", 1, "failed")
    session.ran("make test", 0, "ok")
    seen = [(event["run"], event["data"]) for event in session.events("agents/agent.command.finished")]
    assert seen[-2:] == [(run, {"command": "make test", "exitCode": code}) for code in (1, 0)]


@only("dialect", ["codex"], indirect=True)
def test_exit_code_the_agent_has_not_told_is_not_made_up(session):
    session.leads()
    session.send(*session.dialect.ran("make test", 0, "ok"))
    session.rollout({"type": "session_meta", "payload": {"id": SESSION}})
    session.send(*session.dialect.ran("make test", 0, "ok"))
    assert session.data("agents/agent.command.finished")[-2:] == [{"command": "make test"}] * 2


# Неудачную команду Cursor называет выводом: кода в событии нет, а строка запуска привязывает сессию.
@only("dialect", ["cursor"], indirect=True)
def test_failed_command_of_cursor_binds_the_session_and_has_no_code(session):
    session.workflow("t-step", {"main": [agent("t-step.main/work")]})
    output = session.ah("workflow", "run", "t-step").out
    call = {"tool_name": "Shell", "tool_input": {"command": "ah workflow run t-step", "cwd": ""}}
    session.send("postToolUseFailure", {**call, "error_message": output, "failure_type": "error", "is_interrupt": False})
    assert session.data("engine/session.bound") == [{"session": SESSION}]
    session.send("postToolUseFailure", {**call, "error_message": output, "failure_type": "error", "is_interrupt": False})
    assert session.data("agents/agent.command.finished") == [{"command": "ah workflow run t-step"}]


# У Claude Code такой код бывает и не ошибкой: grep ничего не нашел.
@only("dialect", ["claude-code"], indirect=True)
@only("extra, codes", [({"returnCodeInterpretation": "No matches found"}, [1]), ({"backgroundTaskId": "b1"}, [None])])
def test_response_that_is_not_a_plain_success(session, extra, codes):
    session.leads()
    event, payload = session.dialect.ran("grep x a.txt", 0, "")
    payload["tool_response"] |= extra
    session.send(event, payload)
    assert [data.get("exitCode") for data in session.data("agents/agent.command.finished") if data["command"] == "grep x a.txt"] == codes


def test_message_of_a_human_is_a_command(session):
    session.leads()
    decision, text = session.says("ah workflow cancel --reason enough")
    assert session.events("engine/run.cancelled")[0]["data"]["source"] == "message"
    assert decision == "context" and text


def test_message_with_a_wrong_flag_is_stopped(session):
    session.workflow("t-step", {"main": []})
    word = {"codex": "$"}.get(session.dialect.name, "/")
    decision, reason = session.says(f"{word}ah-t-step --no-such-flag 1")
    assert decision == "deny" and "no-such-flag" in reason


def test_stop_returns_the_session_to_its_task(session):
    session.leads()
    decision, text = session.send(session.dialect.stop, {"stop_hook_active": False})
    assert decision == "continue" and session.attempt() in text
    assert session.send(session.dialect.stop, {"stop_hook_active": True}) is None


def test_session_that_starts_again_gets_its_task(session):
    session.leads()
    decision, text = session.send(session.dialect.start, {"source": "resume"})
    assert decision == "context" and session.attempt() in text


# Длиннее агент не примет вовсе.
@only("dialect", ["cursor"], indirect=True)
def test_long_context_is_cut_with_the_command_that_shows_it_whole(session):
    session.workflow("t-step", {"main": [{"id": "work", "uses": "agent", "report": "t-step.main/work", "acceptance": ["checks"],
                                          "with": {"role": "developer", "prompt": "t-step.main/work"}}]})
    session.contract("t-step.main/work", "  common: [requirements]", "Long. " * 4000)
    session.commit("long")
    result = session.ah("workflow", "run", "t-step")
    session.ran("ah workflow run t-step", output=result.out)
    _, text = session.send(session.dialect.start, {})
    assert len(text) <= 10000 and "ah workflow next" in text


def test_edit_of_the_coordinator_is_denied(session, tmp_path):
    session.leads(parallel="2")
    for path in ("notes.txt", session.root / "notes.txt"):
        decision, reason = session.edits(path)
        assert decision == "deny" and reason
    assert session.edits(tmp_path / "report.json") is None
    assert session.edits("notes.txt", agent_id="a1", agent_type="general-purpose") is None


# Путь у события один, а файлов в патче бывает несколько.
@only("dialect", ["codex"], indirect=True)
def test_file_outside_the_working_copy_is_the_one_a_patch_is_judged_by(session, tmp_path):
    rule = "def rule(event, run):\n    return {'decision': 'deny', 'reason': event['input']['path']}\n"
    session.write(".ah/workflows/t-step/hooks/deny.py", rule)
    session.workflow("t-step", {"main": [{"id": "work", "uses": "agent", "report": "t-step.main/work", "acceptance": ["checks"],
                                          "with": {"role": "developer", "prompt": "t-step.main/work"}}]},
                     hooks={"deny": {"event": "tool.before"}})
    session.ran("ah workflow run t-step", output=session.ah("workflow", "run", "t-step").out)
    outside = tmp_path / "other.txt"
    patch = f"*** Begin Patch\n*** Update File: a.txt\n*** Move to: b.txt\n@@\n-a\n+b\n*** Delete File: {outside}\n*** End Patch"
    given = {"tool_name": "apply_patch", "tool_input": {"command": patch}}
    assert session.send("PreToolUse", {**given, "cwd": str(session.root)}) == ("deny", str(outside))


def test_machine_file_with_secrets_is_not_read(session):
    session.leads()
    machine, link = session.machine.config, session.root / "link.yaml"
    session.machine.write_config({})
    link.symlink_to(machine)
    for path in (machine, link):
        decision, reason = session.send(*session.dialect.reads(str(path)))
        assert decision == "deny" and reason
    assert session.send(*session.dialect.reads(str(session.root / "README.md"))) is None
    foreign = {"tool_name": "mcp__x__read", "tool_input": {"path": [str(machine)]}}   # форму входа чужого инструмента задает не агент
    assert session.send(session.dialect.before, foreign) is None


@only("dialect", ["claude-code", "cursor"], indirect=True)
def test_search_does_not_show_the_machine_file(session):
    session.leads()
    session.machine.write_config({})
    before, key = session.dialect.before, "path" if session.dialect.name == "claude-code" else "file_path"
    for path in (session.machine.config, session.machine.config.parent):
        assert session.send(before, {"tool_name": "Grep", "tool_input": {"pattern": "token", key: str(path)}})[0] == "deny"
    assert session.send(before, {"tool_name": "Grep", "tool_input": {"pattern": "token"}}) is None   # поиск идет по каталогу сессии


@only("dialect", ["claude-code", "cursor"], indirect=True)
def test_read_file_is_written(session):
    session.leads()
    event, payload = session.dialect.reads(str(session.root / "README.md"))
    if session.dialect.name == "claude-code":
        event, payload = "PostToolUse", {**payload, "tool_response": {"type": "text", "file": {"content": "x"}}}
    session.send(event, {**payload, "agent_id": "a1", "agent_type": "Explore"})
    assert session.data("agents/agent.file.read") == [{"path": str(session.root / "README.md"), "subagent": "a1"}]


@only("dialect", ["claude-code", "cursor"], indirect=True)
def test_subagents_are_counted(session):
    session.leads(parallel="1")
    claude = session.dialect.name == "claude-code"
    start, stop = ("SubagentStart", "SubagentStop") if claude else ("subagentStart", "subagentStop")

    def sent(event, name):
        given = {"agent_id": name, "agent_type": "Explore"} if claude else \
            {"conversation_id": "child", "parent_conversation_id": SESSION, "subagent_id": name, "subagent_type": "Explore"}
        return session.send(event, given)

    assert sent(start, "a") is None
    refused = sent(start, "b")
    assert refused is None if claude else refused[0] == "deny"   # Claude Code запрета на запуск не исполняет
    sent(stop, "a")
    assert [data["subagent"] for data in session.data("engine/agent.subagent.started")] == ["a", "b"]
    assert [data["subagent"] for data in session.data("engine/agent.subagent.finished")] == ["a"]


@pytest.fixture
def asking(session):
    """Session whose run waits for a human."""
    session.workflow("t-ask", {"main": [{"id": "reply", "uses": "wait", "with": {"event": "engine/human.reply"}}]})
    result = session.ah("workflow", "run", "t-ask")
    begun(result)
    session.ran("ah workflow run t-ask", output=result.out)
    return session


@only("dialect", ["claude-code"], indirect=True)
@only("tag, head", [("task-notification", ""), ("cross-session-message", ""), ("agent-message", "Another Claude session sent a message:\n")])
def test_message_not_from_a_human_is_no_answer(asking, tag, head):
    asking.says(f'{head}<{tag} from="s2">\nLooks good.\n</{tag}>')
    assert not asking.data("engine/human.reply")
    asking.says("Rename the file.")
    assert asking.data("engine/human.reply")[0]["text"] == "Rename the file."


# Слова ответа выбрал человек, а вопрос и варианты написал агент.
@only("dialect", ["claude-code"], indirect=True)
def test_answer_to_a_question_of_the_agent_is_an_answer_of_the_human(asking):
    questions = [{"question": "Accept?", "header": "x", "options": [{"label": "Yes"}, {"label": "Rename the file"}]}]
    given = {"tool_name": "AskUserQuestion", "tool_input": {"questions": questions, "answers": {"Accept?": "Yes"}}}
    asking.send("PreToolUse", given)
    assert not asking.data("engine/human.reply")
    asking.send("PostToolUse", {**given, "tool_response": {"questions": questions, "answers": {"Accept?": "Rename the file"}}})
    assert asking.data("engine/human.reply")[0]["text"] == "Rename the file"


def test_session_without_a_run_gets_no_decisions(session):
    dialect = session.dialect
    assert session.says("Hello") is None
    assert session.edits("notes.txt") is None
    assert session.ran("ls") is None
    assert session.send(*dialect.reads(str(session.machine.config))) is None
    for event in (dialect.start, dialect.stop):
        assert session.send(event, {}) is None
