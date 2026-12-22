"""Core hook rules of core/hooks.json and extension hook rules through ah hook with the fake agent."""

import json


def hook(project, event, session="s1"):
    """Sends a common hook event through ah hook fake <event>; agents.fake passes the common form through."""
    payload = {"agent": "fake", "session": session, **event}
    result = project.ah("hook", "fake", event["event"], input=json.dumps(payload))
    assert result.code == 0, result.err
    return json.loads(result.out) if result.out.strip() else None


def bound(flow, workflow="t-flow", session="s1"):
    """Runs a workflow the way the agent of a session does: ah workflow run, then tool.after of that shell call."""
    assert flow.ah("workflow", "run", workflow).code == 0
    hook(flow, {"event": "tool.after", "tool": "Shell", "input": {"command": f"ah workflow run {workflow}"},
                "exitCode": 0}, session)
    assigned = flow.events("core/agent.task.assigned")
    return assigned[-1]["data"]["attempt"] if assigned else None


def read(path):
    return {"event": "tool.before", "tool": "Read", "input": {"path": path}}


def test_outside_run_hook_is_silent(project):
    result = project.ah("hook", "fake", "stop", input=json.dumps({"agent": "fake", "session": "s1", "event": "stop"}))
    assert (result.code, result.out) == (0, "")


def test_hook_without_cached_release_is_silent(project):
    project.lock(kit="9.9.9")
    result = project.ah("hook", "fake", "stop", input="{}")
    assert (result.code, result.out, result.err) == (0, "", "")


LS = {"event": "tool.after", "tool": "Shell", "input": {"command": "ls"}, "exitCode": 0}


def test_first_tool_after_binds_the_session_once(flow):
    bound(flow)
    hook(flow, LS, "other")
    assert flow.data("core/session.bound") == [{"session": "s1"}]


def test_skill_in_a_new_session_moves_the_run_to_it(flow):
    bound(flow)
    bound(flow, session="s2")
    assert flow.data("core/run.resumed")[-1] == {"by": "run"}
    assert flow.data("core/session.bound") == [{"session": "s1"}, {"session": "s2"}]
    assert hook(flow, {"event": "stop"}) is None
    assert hook(flow, {"event": "stop"}, "s2")["decision"] == "continue"


def test_tool_after_before_the_run_does_not_bind(flow):
    hook(flow, LS)
    flow.start()
    assert hook(flow, {"event": "stop"}) is None
    assert not flow.events("core/session.bound")


def test_hook_with_bad_arguments_in_a_run_is_silent(flow):
    bound(flow)
    for args in ([], ["no-such-agent", "stop"], ["fake", "no-such-event"]):
        result = flow.ah("hook", *args, input=json.dumps({"agent": "fake", "session": "s1", "event": "stop"}))
        assert (result.code, result.out) == (0, "")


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
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow cancel --reason stop", "human": True})
    assert flow.data("core/run.cancelled")[-1] == {"reason": "stop"}


def test_agent_command_message_is_not_executed_as_human(flow):
    bound(flow)
    hook(flow, {"event": "prompt.submit", "prompt": "ah workflow cancel", "human": False})
    assert not flow.events("core/run.cancelled")


def test_run_inputs_from_message_reach_the_run(flow):
    assert hook(flow, {"event": "prompt.submit", "prompt": "/ah-t-flow --note hello", "human": True}) in (
        None, {"decision": "allow"})
    assert flow.ah("workflow", "run", "t-flow").code == 0
    data = flow.data("core/run.started")[0]
    assert (data["inputs"]["note"], data["sources"]["note"]) == ("hello", "message")


def test_unknown_run_input_in_message_is_denied(flow):
    decision = hook(flow, {"event": "prompt.submit", "prompt": "/ah-t-flow --no-such-input 1", "human": True})
    assert decision["decision"] == "deny"
    assert decision["reason"]


def test_extension_rule_is_silent_outside_run(ruled):
    assert hook(ruled, read("secret.txt")) is None
    assert not ruled.events("core/hook.denied")


def test_extension_rule_denial_is_journaled(ruled):
    bound(ruled)
    decision = hook(ruled, read("secret.txt"))
    assert decision == {"decision": "deny", "reason": "secret file"}
    assert ruled.data("core/hook.denied") == [
        {"event": "tool.before", "rule": "agents.fake/deny-secret", "reason": "secret file"}]


def test_extension_rule_rewrite_is_journaled(ruled):
    bound(ruled)
    decision = hook(ruled, read("old.txt"))
    assert decision == {"decision": "rewrite", "input": {"path": "new.txt"}}
    assert ruled.data("core/hook.rewritten") == [{"event": "tool.before", "rule": "agents.fake/rewrite-old"}]


def test_silent_rules_allow(ruled):
    bound(ruled)
    assert hook(ruled, read("other.txt")) in (None, {"decision": "allow"})
    assert not ruled.events("core/hook.denied", "core/hook.rewritten")


def test_same_denial_blocks_the_run(ruled):
    ruled.config({"engine": {"limits": {"sameDenial": 2}}})
    ruled.commit("limit")
    bound(ruled)
    hook(ruled, read("secret.txt"))
    assert not ruled.events("core/run.blocked")
    hook(ruled, read("secret.txt"))
    assert ruled.data("core/run.blocked")[-1]["cause"] == "sameDenial"
