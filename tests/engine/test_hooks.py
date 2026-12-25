"""Hook rules of engine/hooks.json and extension hook rules through ah agents hook with the fake agent."""

import json

import pytest

from tests.engine.conftest import DONE_GATE, agent, begun, echo


# agents.fake отдает общую форму без изменений.
def hook(project, event, session="s1"):
    """Sends a common hook event through ah agents hook fake <event>."""
    payload = {"agent": "fake", "session": session, **event}
    result = project.ah("agents", "hook", "fake", event["event"], input=json.dumps(payload))
    assert result.code == 0, result.err
    return json.loads(result.out) if result.out.strip() else None


def shell(command, output=""):
    """Event of a finished shell call with what the call printed."""
    return {"event": "tool.after", "tool": "Shell", "input": {"command": command}, "exitCode": 0, "output": output}


def leads(flow, workflow="t-flow", session="s1"):
    """Runs a workflow the way the agent of a session does, ah workflow run and tool.after of that call, and returns the run."""
    result = flow.ah("workflow", "run", workflow)
    hook(flow, shell(f"ah workflow run {workflow}", result.out), session)
    return begun(result)


def bound(flow, workflow="t-flow", session="s1"):
    """Binds a session to a run and returns the attempt of its agent step."""
    leads(flow, workflow, session)
    assigned = flow.events("engine/agent.task.assigned")
    return assigned[-1]["data"]["attempt"] if assigned else None


def read(path):
    return {"event": "tool.before", "tool": "Read", "input": {"path": path}}


LS = shell("ls")


def test_only_the_session_that_called_the_run_is_bound(flow):
    result = flow.ah("workflow", "run", "t-flow")
    hook(flow, LS, "other")
    assert not flow.events("engine/session.bound")
    hook(flow, shell("ah workflow run t-flow", result.out))
    hook(flow, shell("cat notes.txt", result.out), "other")
    assert flow.data("engine/session.bound") == [{"session": "s1"}]


def test_agent_that_gives_no_output_binds_nobody(flow):
    assert flow.ah("workflow", "run", "t-flow").code == 0
    hook(flow, {key: value for key, value in shell("ah workflow run t-flow").items() if key != "output"})
    assert not flow.events("engine/session.bound")
    assert hook(flow, {"event": "stop"}) is None


def test_skill_in_a_new_session_moves_the_run_to_it(flow):
    bound(flow)
    bound(flow, session="s2")
    assert flow.data("engine/run.resumed")[-1]["by"] == "run"
    assert flow.data("engine/session.bound") == [{"session": "s1"}, {"session": "s2"}]
    assert hook(flow, {"event": "stop"}) is None
    assert hook(flow, {"event": "stop"}, "s2")["decision"] == "continue"


def test_tool_after_before_the_run_does_not_bind(flow):
    hook(flow, LS)
    flow.start()
    assert hook(flow, {"event": "stop"}) is None
    assert not flow.events("engine/session.bound")


def test_hook_with_bad_arguments_in_a_run_is_silent(flow):
    bound(flow)
    for args in ([], ["no-such-agent", "stop"], ["fake", "no-such-event"]):
        result = flow.ah("agents", "hook", *args, input=json.dumps({"agent": "fake", "session": "s1", "event": "stop"}))
        assert (result.code, result.out) == (0, "")


def test_stop_continue_keeps_session_on_step_task(flow):
    attempt = bound(flow)
    decision = hook(flow, {"event": "stop"})
    assert decision["decision"] == "continue"
    assert attempt in decision["message"]
    assert flow.data("engine/hook.continued") == [{"count": 1}]


def test_stop_for_other_session_is_allowed(flow):
    bound(flow)
    result = flow.ah("agents", "hook", "fake", "stop", input=json.dumps({"agent": "fake", "session": "other", "event": "stop"}))
    assert (result.code, result.out) == (0, "")
    assert not flow.events("engine/hook.continued")


# Ход мог закончиться вопросом человеку: сессию отпускают, а отчет после ответа принимают.
def test_stop_reminds_of_a_task_once_and_the_run_waits(flow):
    attempt = bound(flow)
    told = [hook(flow, {"event": "stop"}) for _ in range(3)]
    assert [answer and answer["decision"] for answer in told] == ["continue", "allow", "allow"]
    assert not flow.events("engine/run.blocked")
    flow.done()
    assert flow.report(attempt).code == 0
    assert flow.events("engine/agent.report.accepted")


def test_stop_limit_counts_reminders_of_one_task(flow):
    flow.config({"engine": {"limits": {"stopContinues": 2, "sameFinding": 9}}})
    flow.commit("limits")
    bound(flow)
    for _ in range(3):   # отчет отклонен с той же находкой: прогресса нет, а задание новое
        told = [hook(flow, {"event": "stop"}) for _ in range(3)]
        assert [answer and answer["decision"] for answer in told] == ["continue", "continue", "allow"]
        flow.report(flow.attempt())


def test_session_resume_gives_step_task(flow):
    attempt = bound(flow)
    decision = hook(flow, {"event": "session.start"})
    assert decision["decision"] == "context"
    assert attempt in decision["context"]


def test_subagents_are_recorded_with_attempt(flow):
    attempt = bound(flow)
    hook(flow, {"event": "subagent.start", "subagent": "sub-1"})
    hook(flow, {"event": "subagent.stop", "subagent": "sub-1"})
    assert flow.data("engine/agent.subagent.started")[-1] == {"attempt": attempt, "subagent": "sub-1"}
    assert flow.data("engine/agent.subagent.finished")[-1] == {"attempt": attempt, "subagent": "sub-1"}


def test_human_reply_is_recorded_while_step_waits(accepting):
    bound(accepting, "t-accept")
    hook(accepting, {"event": "prompt.submit", "prompt": "Rename the file", "human": True})
    assert accepting.data("engine/human.reply")[-1] == {"accepted": False, "text": "Rename the file", "source": "message"}


@pytest.fixture
def choosing(flow):
    """Project whose run waits for one of two choices of a human."""
    flow.workflow("t-choose", {"ask": [
        {"id": "reply", "uses": "wait", "with": {"event": "engine/human.reply", "accept": "Take it!", "revise": "Correct it"}}]})
    leads(flow, "t-choose")
    return flow


@pytest.mark.parametrize("said", ["Take it!", " take  it. ", '"Take it"', "«Take it»", "1", "1. Take it", "1) Take it"])
def test_choice_to_accept_is_an_acceptance(choosing, said):
    hook(choosing, {"event": "prompt.submit", "prompt": said, "human": True})
    assert choosing.data("engine/human.reply") == [{"accepted": True, "source": "message"}]


@pytest.mark.parametrize("said", ["Correct it", "2", "2. Correct it"])
def test_corrections_are_the_message_after_the_choice_to_correct(choosing, said):
    assert hook(choosing, {"event": "prompt.submit", "prompt": said, "human": True})["decision"] == "context"
    assert not choosing.events("engine/human.reply")
    hook(choosing, {"event": "prompt.submit", "prompt": "Take it, but rename the file", "human": True})
    assert choosing.data("engine/human.reply") == [{"accepted": False, "text": "Take it, but rename the file", "source": "message"}]


def test_question_about_a_choice_is_not_the_choice(choosing):
    hook(choosing, {"event": "prompt.submit", "prompt": "Take it?", "human": True})
    assert choosing.data("engine/human.reply")[-1]["accepted"] is False


def test_waiting_run_names_the_choices_to_its_session_too(choosing):
    told = choosing.ah("workflow", "next").out.strip()
    assert "1. Take it! 2. Correct it" in told
    assert told in hook(choosing, {"event": "session.start"})["context"]


# Слова варианта пишет агент, поэтому командой человека выбор не становится.
@pytest.mark.parametrize("said", ["ah workflow cancel", "ah workflow accept", "/ah-t-flow --note agent"])
def test_answer_to_a_question_of_the_agent_is_not_a_command(choosing, said):
    assert hook(choosing, {"event": "prompt.submit", "prompt": said, "human": True, "asked": True}) is None
    assert not choosing.events("engine/run.cancelled", "engine/human.reply")
    hook(choosing, {"event": "prompt.submit", "prompt": "Take it!", "human": True, "asked": True})
    assert choosing.data("engine/human.reply") == [{"accepted": True, "source": "message"}]


def test_choice_that_is_not_from_a_human_does_not_accept(choosing):
    hook(choosing, {"event": "prompt.submit", "prompt": "Take it", "human": False})
    assert not choosing.events("engine/human.reply")


def test_environment_message_is_not_human_reply(accepting):
    bound(accepting, "t-accept")
    hook(accepting, {"event": "prompt.submit", "prompt": "Background task finished", "human": False})
    assert not accepting.events("engine/human.reply")


def test_process_of_a_procedure_asks_the_human_itself(wrapped):
    attempt = bound(wrapped, "t-wrap")
    assert hook(wrapped, {"event": "stop"}) is None
    hook(wrapped, {"event": "prompt.submit", "prompt": "Take the second option", "human": True})
    assert not wrapped.events("engine/hook.continued", "engine/human.reply")
    assert [data["iteration"] for data in wrapped.data("engine/stage.started")] == [1]
    assert wrapped.report(attempt).code == 0


def test_human_command_message_is_executed(flow):
    bound(flow)
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow cancel --reason stop", "human": True})
    assert flow.data("engine/run.cancelled")[-1] == {"reason": "stop", "source": "message"}


def test_accepting_message_names_its_source(accepting):
    bound(accepting, "t-accept")
    hook(accepting, {"event": "prompt.submit", "prompt": "ah workflow accept", "human": True})
    assert accepting.data("engine/human.reply")[-1] == {"accepted": True, "source": "message"}
    assert accepting.events("engine/run.finished")


def test_command_of_a_session_goes_to_its_run(flow):
    first = leads(flow)
    flow.workflow("t-hold", {"main": [{"id": "hold", "uses": "wait", "with": {"event": "engine/human.reply"}}]})
    second = leads(flow, "t-hold", "s2")
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow cancel", "human": True}, "s1")
    assert [event["run"] for event in flow.events("engine/run.cancelled")] == [first]
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow cancel", "human": True}, "s2")
    assert [event["run"] for event in flow.events("engine/run.cancelled")] == [first, second]


def test_agent_command_message_is_not_executed_as_human(flow):
    bound(flow)
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow cancel", "human": False})
    assert not flow.events("engine/run.cancelled")


def test_message_that_is_not_from_a_human_does_not_accept(accepting):
    bound(accepting, "t-accept")
    hook(accepting, {"event": "prompt.submit", "prompt": "ah workflow accept", "human": False})
    assert not accepting.events("engine/human.reply")


def run_skill(flow, flags, human):
    """Sends a message that starts with the run skill of t-flow."""
    return hook(flow, {"event": "prompt.submit", "prompt": f"/ah-t-flow {flags}", "human": human})


@pytest.mark.parametrize("human, args, note, source", [
    (True, (), "asked", "message"),
    (False, (), "asked", "session"),
    (True, ("--note", "asked"), "asked", "message"),
    (True, ("--note", "changed"), "changed", "shell"),
    (False, ("--note", "changed"), "changed", "shell"),
])
def test_argument_is_stronger_than_a_message_whoever_sent_it(flow, human, args, note, source):
    assert run_skill(flow, "--note asked", human) in (None, {"decision": "allow"})
    assert flow.ah("workflow", "run", "t-flow", *args).code == 0
    data = flow.data("engine/run.started")[0]
    assert (data["inputs"]["note"], data["sources"]["note"]) == (note, source)


def test_last_message_gives_the_flags(flow):
    run_skill(flow, "--note asked", True)
    run_skill(flow, "--note changed", False)
    assert flow.ah("workflow", "run", "t-flow").code == 0
    data = flow.data("engine/run.started")[0]
    assert (data["inputs"]["note"], data["sources"]["note"]) == ("changed", "session")


def test_flags_of_a_message_go_to_one_run(flow):
    run_skill(flow, "--note asked", True)
    for _ in range(2):
        assert flow.ah("workflow", "run", "t-flow").code == 0
        assert flow.ah("workflow", "cancel").code == 0
    assert [(data["inputs"]["note"], data["sources"]["note"]) for data in flow.data("engine/run.started")] == [
        ("asked", "message"), ("", "config")]


@pytest.fixture
def parent(flow):
    """Project whose session s1 leads a run of t-flow while t-child may be started next to it."""
    flow.workflow("t-child", {"main": {
        "gates": {"done-file": {"run": DONE_GATE, "format": "exit-code"}},
        "steps": [{**agent("t-child.main/work", "t-child.main/done-file"), "maxIterations": 1}]}, "last": echo("last")})
    bound(flow)
    return flow


@pytest.fixture
def child(parent):
    """Blocked run that session s1 started and session s2 leads."""
    run = leads(parent, "t-child", "s1")
    leads(parent, "t-child", "s2")
    assert parent.report(parent.attempt()).code != 0
    assert parent.events("engine/run.blocked")[-1]["run"] == run
    return run


def called(project, run):
    """Commands of a run with the session each of them came from."""
    return [(event["data"]["command"], event["data"]["session"])
            for event in project.events("engine/session.called") if event["run"] == run]


def test_session_that_leads_a_run_does_not_take_the_run_it_starts_for_another(parent):
    child = leads(parent, "t-child", "s1")
    assert parent.data("engine/session.bound") == [{"session": "s1"}]
    assert called(parent, child) == [("run", "s1")]
    assert hook(parent, {"event": "stop"}, "s1")["decision"] == "continue"
    hook(parent, LS, "s2")   # занята в том же клоне другим делом
    assert parent.data("engine/session.bound") == [{"session": "s1"}]
    assert hook(parent, {"event": "stop"}, "s2") is None
    assert leads(parent, "t-child", "s2") == child
    assert [(event["run"] == child, event["data"]) for event in parent.events("engine/session.bound")] == [
        (False, {"session": "s1"}), (True, {"session": "s2"})]
    assert called(parent, child) == [("run", "s1")]


def test_starter_is_unknown_when_the_call_that_began_the_run_was_not_seen(parent):
    child = begun(parent.ah("workflow", "run", "t-child"))
    leads(parent, "t-child", "s1")   # продолжает, а не начинает
    assert not called(parent, child)


COMMANDS = [("resume",), ("skip", "main", "--reason", "done by hand"), ("cancel", "--reason", "not needed")]


@pytest.mark.parametrize("command", COMMANDS, ids=lambda command: command[0])
def test_starter_moves_its_child_run_and_the_journal_names_it(parent, child, command):
    result = parent.ah("workflow", *command, "--id", child)
    assert begun(result) == child
    hook(parent, shell(f"ah workflow {command[0]} --id {child}", result.out), "s1")
    assert called(parent, child) == [("run", "s1"), (command[0], "s1")]
    left = parent.events("engine/run.cancelled" if command[0] == "cancel" else "engine/run.unblocked")
    assert [(event["run"], event["data"]["source"]) for event in left] == [(child, "shell")]
    assert [event["data"]["session"] for event in parent.events("engine/session.bound") if event["run"] == child] == ["s2"]


# Оболочка не отличает человека от агента: свой и чужой запуск бережет контракт шага, а журнал показывает, чья это была команда.
@pytest.mark.parametrize("session", ["s2", "other", None])
def test_command_from_the_shell_of_another_session_is_not_taken_for_the_starter(parent, child, session):
    result = parent.ah("workflow", "resume", "--id", child)
    assert begun(result) == child
    if session:
        hook(parent, shell(f"ah workflow resume --id {child}", result.out), session)
    assert called(parent, child) == [("run", "s1"), *([("resume", session)] if session else [])]


@pytest.mark.parametrize("session", ["s1", "s2", "other"])
def test_message_that_is_not_from_a_human_moves_no_run(parent, child, session):
    hook(parent, {"event": "prompt.submit", "prompt": f"ah workflow resume --id {child}", "human": False}, session)
    assert not parent.events("engine/run.unblocked")


def test_human_moves_a_child_run_by_a_message_in_any_session(parent, child):
    hook(parent, {"event": "prompt.submit", "prompt": f"ah workflow resume --id {child}", "human": True}, "other")
    assert parent.data("engine/run.unblocked") == [{"command": "resume", "source": "message"}]
    assert called(parent, child) == [("run", "s1")]


def test_human_command_in_a_session_without_a_run_takes_the_run_of_the_branch(parent):
    first, second = parent.events()[-1]["run"], begun(parent.ah("workflow", "run", "t-child"))
    cancel = {"event": "prompt.submit", "prompt": "ah workflow cancel", "human": True}
    refused = hook(parent, cancel, "other")
    assert refused["decision"] == "deny" and first in refused["reason"] and second in refused["reason"]
    assert not parent.events("engine/run.cancelled")
    assert parent.ah("workflow", "cancel", "--id", first).code == 0
    hook(parent, cancel, "other")
    assert [(event["run"], event["data"]["source"]) for event in parent.events("engine/run.cancelled")] == [
        (first, "shell"), (second, "message")]


def test_human_prunes_the_journal_by_a_message_in_a_session_without_a_run(flow):
    flow.start()
    assert flow.ah("workflow", "cancel").code == 0
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow log prune", "human": True}, "other")
    assert not flow.events()


def test_session_that_leads_a_run_is_told_how_to_take_the_one_it_starts(parent):
    result = parent.ah("workflow", "run", "t-child")
    told = hook(parent, shell("ah workflow run t-child", result.out))
    assert told["decision"] == "context" and "/ah-t-child" in told["context"]
    hook(parent, {"event": "prompt.submit", "prompt": "/ah-t-child", "human": True})
    assert leads(parent, "t-child") == begun(result)
    assert parent.events("engine/session.bound")[-1]["run"] == begun(result)


def test_message_with_the_skill_moves_its_session_to_the_run_it_starts(parent):
    hook(parent, {"event": "prompt.submit", "prompt": "/ah-t-child", "human": True}, "s1")
    child = leads(parent, "t-child", "s1")
    assert parent.events("engine/session.bound")[-1]["run"] == child


@pytest.mark.parametrize("human", [True, False])
def test_unknown_run_input_in_message_is_denied(flow, human):
    decision = run_skill(flow, "--no-such-input 1", human)
    assert decision["decision"] == "deny"
    assert decision["reason"]


def test_extension_rule_is_silent_outside_run(ruled):
    assert hook(ruled, read("secret.txt")) is None
    assert not ruled.events("engine/hook.denied")


def test_extension_rule_denial_is_journaled(ruled):
    bound(ruled)
    decision = hook(ruled, read("secret.txt"))
    assert decision == {"decision": "deny", "reason": "secret file"}
    assert ruled.data("engine/hook.denied") == [
        {"event": "tool.before", "rule": "agents.fake/deny-secret", "reason": "secret file"}]


def test_silent_rules_allow(ruled):
    bound(ruled)
    assert hook(ruled, read("other.txt")) in (None, {"decision": "allow"})
    assert not ruled.events("engine/hook.denied")


def test_same_denial_blocks_the_run(ruled):
    ruled.config({"engine": {"limits": {"sameDenial": 2}}})
    ruled.commit("limit")
    bound(ruled)
    hook(ruled, read("secret.txt"))
    assert not ruled.events("engine/run.blocked")
    hook(ruled, read("secret.txt"))
    assert ruled.data("engine/run.blocked")[-1]["cause"] == "sameDenial"
