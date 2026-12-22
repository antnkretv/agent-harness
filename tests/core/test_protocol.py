"""Action protocol of code extensions, core.api.call and ah call, core.api.workflows, module and extension loading."""

import json

import pytest

from core.api import call, journal, workflows

URL = {"steps": [{"id": "url", "uses": "git.file-url", "with": {"path": "README.md", "line": 1}}]}
URL_OK = {"status": "success", "data": {"url": "u"}}


def url_run(project, **kwargs):
    project.workflow("t-url", URL)
    return project.ah("workflow", "run", "t-url", **kwargs)


def output(project, step):
    return [d["output"] for e in project.events("core/step.finished") if e["step"] == step for d in [e["data"]]]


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
    assert (ctx["step"], ctx["workflow"]) == ("url", "t-url")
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
    assert project.data("core/step.failed")[-1]["status"] == "error"


def test_with_outside_action_schema_fails_before_first_step(project):
    project.workflow("t-url", {"steps": [{"id": "url", "uses": "git.file-url", "with": {"line": 1}}]})
    assert project.ah("workflow", "run", "t-url").refused(2)


def test_failure_result_gives_step_failure_with_findings(project):
    finding = {"ruleId": "git.fake/x", "message": {"text": "no file"}}
    project.reply("git.fake", "file-url", {"status": "failure", "findings": [finding]})
    assert url_run(project).code == 1
    assert project.data("core/step.failed")[-1] == {"status": "failure", "findings": [finding]}


def test_error_result_is_exit_3(project):
    project.reply("git.fake", "file-url", {"status": "error", "cause": "network down"})
    assert url_run(project).code == 3


def test_pending_result_waits(project):
    project.reply("git.fake", "file-url", {"status": "pending"})
    assert url_run(project).code == 0
    assert project.events("core/step.waiting")
    assert not project.events("core/run.finished")


def test_extension_events_go_to_journal(project):
    project.manifest("git.fake", events={"pinged": {"version": 1, "data": {"n": "int"}}})
    project.reply("git.fake", "file-url", {**URL_OK, "events": [{"type": "git.fake/pinged", "data": {"n": 1}}]})
    assert url_run(project).code == 0
    assert project.data("git.fake/pinged")[-1] == {"n": 1}


def test_undeclared_extension_event_is_error(project):
    project.reply("git.fake", "file-url", {**URL_OK, "events": [{"type": "git.fake/undeclared", "data": {}}]})
    assert url_run(project).code == 3
    assert not project.events("git.fake/undeclared")
    assert project.data("core/step.failed")[-1]["status"] == "error"


def test_broken_extension_output_is_error(project):
    project.write(".fake/git.fake.file-url.json", "not json")
    assert url_run(project).code == 3


def ah_call(project, requires):
    """agents.fake runs ah call git.file-url while answering the transcript action of step t."""
    if requires:
        project.manifest("agents.fake", requires=["git.file-url"])
    project.reply("agents.fake", "transcript", {"ah": ["call", "git.file-url"], "input": {"path": "README.md"},
                                                "result": {"status": "success", "data": {"calls": [], "subagents": []}}})
    project.reply("git.fake", "file-url", {"status": "success", "data": {"url": "https://x/README.md"}})
    project.workflow("t-call", {"steps": [{"id": "t", "uses": "agents.transcript", "with": {"session": "s1"}}]})
    assert project.ah("workflow", "run", "t-call").code == 0
    return json.loads((project.root / ".fake" / "agents.fake.ah.json").read_text(encoding="utf-8"))


def test_ah_call_runs_action_from_requires(project):
    result = ah_call(project, requires=True)
    assert result["code"] == 0
    assert json.loads(result["out"])["data"] == {"url": "https://x/README.md"}
    assert project.requests("git.fake", "file-url")


def test_ah_call_outside_requires_is_refused(project):
    assert ah_call(project, requires=False)["code"] != 0
    assert not project.requests("git.fake", "file-url")


def test_call_without_requires_returns_error(in_project):
    assert call("git.file-url", {"path": "README.md"})["status"] == "error"
    assert not in_project.requests("git.fake")


def test_requires_on_missing_module_is_doctor_finding(project):
    project.manifest("agents.fake", requires=["tracker.get-issue"])
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/requires" in doctor.findings()


def test_workflows_start_runs_to_agent_task_and_resumes(flow, in_project):
    assert workflows.start("t-flow", {"note": "x"}) == "waiting"
    assert workflows.start("t-flow", {"note": "x"}) == "waiting"
    started = list(journal.read(types=["core/run.started"]))
    assert len(started) == 1
    assert started[0]["data"]["sources"]["note"] == "triggers"


def test_workflows_start_in_ci_runs_agent_headless(flow, in_project):
    flow.reply("agents.fake", "run", {"status": "success", "data": {"exitCode": 0, "session": "s1"}})
    workflows.start("t-flow", {}, ci=True, job="develop", change=7)
    [request] = flow.requests("agents.fake", "run")
    assert request["input"]["role"] == "developer"
    assert request["context"]["source"] == "ci:develop"
    assert all(e["source"] == "ci:develop" for e in flow.events())
    assert flow.data("core/agent.task.assigned")[0]["mode"] == "headless"


@pytest.mark.parametrize("change", [
    {"implements": None},
    {"implements": "no-such-module"},
    {"actions": ["not-in-contract"]},
    {"id": "Bad Id"},
])
def test_extension_outside_schema_or_contract_is_invalid_configuration(project, change):
    project.manifest("git.fake", **change)
    assert project.ah("gate").refused(2)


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


def test_extension_count_above_module_limit_is_finding(project, second_git):
    project.config({"git": [{"path": str(project.root / ".fake-ext" / "git.fake")}, {"path": str(second_git)}]})
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/required-modules" in doctor.findings()
