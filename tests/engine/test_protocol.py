"""Actions of modules called by a step, and starting a workflow from module code."""

import json

import pytest

from engine.api import journal, workflows

URL = {"main": [{"id": "url", "uses": "git.file-url", "with": {"path": "README.md", "line": 1}}]}

URL_OK = {"status": "success", "data": {"url": "u"}}


def url_run(project, **kwargs):
    project.workflow("t-url", URL)
    return project.ah("workflow", "run", "t-url", **kwargs)


def output(project, step):
    return [d["output"] for e in project.events("engine/step.finished") if e["step"] == step for d in [e["data"]]]


def test_step_sends_action_request_to_extension(project):
    project.reply("git.fake", "file-url", {"status": "success", "data": {"url": "https://git.example.com/README.md#L1"}})
    assert url_run(project).code == 0
    [request] = project.requests("git.fake", "file-url")
    assert request["protocol"] == 1
    assert request["input"] == {"path": "README.md", "line": 1}
    ctx = request["context"]
    assert ctx["root"] == str(project.root)
    assert (ctx["mode"], ctx["source"]) == ("project", "local")
    assert ctx["settings"]["host"] == "git.example.com"
    assert (ctx["step"], ctx["stage"], ctx["workflow"]) == ("url", "main", "t-url")
    assert output(project, "url") == [{"url": "https://git.example.com/README.md#L1"}]


def test_secret_reaches_only_its_owner(project):
    project.reply("git.fake", "file-url", URL_OK)
    url_run(project, env={"AH_FAKE_TOKEN": "s3cret"})
    assert project.requests("git.fake")[-1]["context"]["settings"]["token"] == "s3cret"
    assert all("s3cret" not in json.dumps(r) for r in project.requests("agents.fake"))
    assert "s3cret" not in json.dumps(project.events())


def test_output_outside_action_type_is_error(project):
    project.reply("git.fake", "file-url", {"status": "success", "data": {"wrong": 1}})
    assert url_run(project).code == 3
    assert project.data("engine/step.failed")[-1]["status"] == "error"


def test_with_outside_action_schema_fails_before_first_step(project):
    project.workflow("t-url", {"main": [{"id": "url", "uses": "git.file-url", "with": {"line": 1}}]})
    assert project.ah("workflow", "run", "t-url").refused(2)


def test_failure_result_gives_step_failure_with_findings(project):
    finding = {"ruleId": "git.fake/x", "message": {"text": "no file"}}
    project.reply("git.fake", "file-url", {"status": "failure", "findings": [finding]})
    assert url_run(project).code == 1
    assert project.data("engine/step.failed")[-1] == {"status": "failure", "findings": [finding]}


def test_pending_result_waits(project):
    project.reply("git.fake", "file-url", {"status": "pending"})
    assert url_run(project).code == 0
    assert project.events("engine/step.waiting")
    assert not project.events("engine/run.finished")


def test_extension_events_go_to_journal(project):
    project.manifest("git.fake", events={"pinged": {"version": 1, "data": {"n": "int"}}})
    project.reply("git.fake", "file-url", {**URL_OK, "events": [{"type": "git.fake/pinged", "data": {"n": 1}}]})
    assert url_run(project).code == 0
    assert project.data("git.fake/pinged")[-1] == {"n": 1}


def test_undeclared_extension_event_is_error(project):
    project.reply("git.fake", "file-url", {**URL_OK, "events": [{"type": "git.fake/undeclared", "data": {}}]})
    assert url_run(project).code == 3
    assert not project.events("git.fake/undeclared")
    assert project.data("engine/step.failed")[-1]["status"] == "error"


def test_broken_extension_output_is_error(project):
    project.write(".fake/git.fake.file-url.json", "not json")
    assert url_run(project).code == 3


def ah_call(project, field=None):
    """agents.fake runs ah call git.file-url while answering the transcript action of step t."""
    if field:
        project.manifest("agents.fake", **{field: ["git.file-url"]})
    project.reply("agents.fake", "transcript", {"ah": ["call", "git.file-url"], "input": {"path": "README.md"},
                                                "result": {"status": "success", "data": {"calls": [], "subagents": []}}})
    project.reply("git.fake", "file-url", {"status": "success", "data": {"url": "https://x/README.md"}})
    project.workflow("t-call", {"main": [{"id": "t", "uses": "agents.transcript", "with": {"session": "s1"}}]})
    assert project.ah("workflow", "run", "t-call").code == 0
    return json.loads((project.root / ".fake" / "agents.fake.ah.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("field", ["requires", "optional"])
def test_ah_call_runs_a_declared_action(project, field):
    result = ah_call(project, field)
    assert result["code"] == 0
    assert json.loads(result["out"])["data"] == {"url": "https://x/README.md"}
    assert project.requests("git.fake", "file-url")


def test_ah_call_outside_requires_is_refused(project):
    assert ah_call(project)["code"] != 0
    assert not project.requests("git.fake", "file-url")


def test_workflows_start_runs_to_agent_task_and_resumes(flow, in_project):
    assert workflows.start("t-flow", {"note": "x"}) == "waiting"
    assert workflows.start("t-flow", {"note": "x"}) == "waiting"
    started = list(journal.read(types=["engine/run.started"]))
    assert len(started) == 1
    assert started[0]["data"]["sources"]["note"] == "caller"


def test_module_code_learns_workflows_and_their_inputs(accepting, in_project):
    assert workflows.declared()["t-accept"]["inputs"] == {"replies": {"type": "string", "default": "max"}}
    assert workflows.inputs("t-accept") == {"replies"}
    assert "feedback" in workflows.inputs("t-accept", "draft")


def test_workflows_start_in_ci_runs_agent_headless(flow, in_project):
    flow.reply("agents.fake", "run", {"status": "success", "data": {"exitCode": 0, "session": "s1"}})
    workflows.start("t-flow", {}, source="ci:nightly", attended=False)
    [request] = flow.requests("agents.fake", "run")
    assert request["input"]["role"] == "developer"
    assert request["context"]["source"] == "ci:nightly"
    assert all(e["source"] == "ci:nightly" for e in flow.events())
    assert flow.data("engine/agent.task.assigned")[0]["mode"] == "headless"


def test_project_extension_is_loaded_by_name(project):
    target = project.root / ".ah" / "extensions" / "git.fake"
    target.parent.mkdir(parents=True)
    (project.root / ".fake-ext" / "git.fake").rename(target)
    project.config({"git": {"path": None, "use": "fake"}})
    project.reply("git.fake", "file-url", URL_OK)
    assert url_run(project).code == 0


def test_required_module_missing_is_finding_and_run_refusal(flow):
    flow.config({"agents": None})
    flow.commit("no agents")
    assert "core/required-modules" in flow.ah("doctor").findings()
    assert flow.ah("workflow", "run", "t-flow").refused(2)
