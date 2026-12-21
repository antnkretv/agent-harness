"""Core hook rules of core/hooks.json through ah hook with the fake agent: common events in, decisions out."""

import json


def hook(project, event):
    """Sends a common hook event through ah hook fake <event>; agents.fake passes the common form through."""
    payload = {"agent": "fake", "session": "s1", **event}
    result = project.ah("hook", "fake", event["event"], input=json.dumps(payload))
    assert result.code == 0, result.err
    return json.loads(result.out) if result.out.strip() else None


def bound(flow, workflow="t-flow"):
    """Runs a workflow the way the agent of session s1 does: tool.before of the shell call, then ah run."""
    hook(flow, {"event": "tool.before", "tool": "Shell", "input": {"command": f"ah run {workflow}"}})
    assert flow.ah("run", workflow).code == 0
    assigned = flow.events("core/agent.task.assigned")
    return assigned[-1]["data"]["attempt"] if assigned else None


def test_outside_run_hook_is_silent(project):
    result = project.ah("hook", "fake", "stop", input=json.dumps({"agent": "fake", "session": "s1", "event": "stop"}))
    assert (result.code, result.out) == (0, "")


def test_hook_without_cached_release_is_silent(project):
    project.lock(kit="9.9.9")
    result = project.ah("hook", "fake", "stop", input="{}")
    assert (result.code, result.out, result.err) == (0, "", "")


def test_session_bind_records_session(flow):
    bound(flow)
    assert flow.data("core/run.started")[0]["session"] == "s1"


def test_run_from_shell_has_no_session(flow):
    flow.start()
    assert "session" not in flow.data("core/run.started")[0]


def test_stop_continue_keeps_session_on_step_task(flow):
    attempt = bound(flow)
    decision = hook(flow, {"event": "stop"})
    assert decision["decision"] == "continue"
    assert attempt in decision["message"]
    assert flow.data("core/hook.continued") == [{"count": 1}]


def test_stop_for_other_session_is_allowed(flow):
    bound(flow)
    result = flow.ah("hook", "fake", "stop", input=json.dumps({"agent": "fake", "session": "other", "event": "stop"}))
    assert (result.code, result.out) == (0, "")
    assert not flow.events("core/hook.continued")


def test_stop_continue_limit_blocks_then_releases(flow):
    flow.config({"engine": {"limits": {"stopContinues": 2}}})
    flow.commit("limit")
    bound(flow)
    hook(flow, {"event": "stop"})
    hook(flow, {"event": "stop"})
    hook(flow, {"event": "stop"})
    assert flow.data("core/run.blocked")[-1]["cause"] == "stopContinues"
    released = hook(flow, {"event": "stop"})
    assert released is not None
    assert released["decision"] != "continue"


def test_session_resume_gives_step_task(flow):
    attempt = bound(flow)
    decision = hook(flow, {"event": "session.start"})
    assert decision["decision"] == "context"
    assert attempt in decision["context"]


def test_subagents_are_recorded_with_attempt(flow):
    attempt = bound(flow)
    hook(flow, {"event": "subagent.start", "subagent": "sub-1"})
    hook(flow, {"event": "subagent.stop", "subagent": "sub-1"})
    assert flow.data("core/agent.subagent.started")[-1] == {"attempt": attempt, "subagent": "sub-1"}
    assert flow.data("core/agent.subagent.finished")[-1] == {"attempt": attempt, "subagent": "sub-1"}


def test_human_reply_is_recorded_while_step_waits(accepting):
    bound(accepting, "t-accept")
    hook(accepting, {"event": "prompt.submit", "prompt": "Rename the file", "human": True})
    assert accepting.data("core/human.reply")[-1] == {"accepted": False, "text": "Rename the file", "source": "message"}


def test_environment_message_is_not_human_reply(accepting):
    bound(accepting, "t-accept")
    hook(accepting, {"event": "prompt.submit", "prompt": "Background task finished", "human": False})
    assert not accepting.events("core/human.reply")


def test_human_command_message_is_executed(flow):
    bound(flow)
    hook(flow, {"event": "prompt.submit", "prompt": "ah cancel --reason stop", "human": True})
    assert flow.data("core/run.cancelled")[-1] == {"reason": "stop"}


def test_agent_command_message_is_not_executed_as_human(flow):
    bound(flow)
    hook(flow, {"event": "prompt.submit", "prompt": "ah cancel", "human": False})
    assert not flow.events("core/run.cancelled")


def test_run_inputs_from_message_reach_the_run(flow):
    assert hook(flow, {"event": "prompt.submit", "prompt": "/ah-run t-flow --note hello", "human": True}) in (
        None, {"decision": "allow"})
    hook(flow, {"event": "tool.before", "tool": "Shell", "input": {"command": "ah run t-flow"}})
    assert flow.ah("run", "t-flow").code == 0
    data = flow.data("core/run.started")[0]
    assert (data["inputs"]["note"], data["sources"]["note"]) == ("hello", "message")


def test_unknown_run_input_in_message_is_denied(flow):
    decision = hook(flow, {"event": "prompt.submit", "prompt": "/ah-run t-flow --no-such-input 1", "human": True})
    assert decision["decision"] == "deny"
    assert decision["reason"]
