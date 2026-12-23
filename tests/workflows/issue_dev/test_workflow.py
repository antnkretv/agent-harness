"""Declaration of the issue-dev workflow: its stages, what only the project sets and the round limit."""

import json

import pytest

LIMIT = "${{ .inputs.rounds }}"
REPLIES = "${{ .inputs.replies }}"


@pytest.mark.parametrize("section", [
    {"inputs": {"rounds": "1"}},
    {"stages": {"review": {"enabled": False}}},
    {"inputs": {"review": "ci"}},
    {"inputs": {"checks": "none"}},
    {"inputs": {"merge": "agent"}},
    {"settings": {"tests": {"e2e": {"run": "true", "format": "exit-code"}}}},
], ids=json.dumps)
def test_personal_layer_may_not_weaken_the_workflow(project, section):
    project.local_config({"workflows": {"issue-dev": section}})
    assert "core/layers" in project.ah("doctor").findings()
    assert project.ah("gate").refused(2)


def test_personal_layer_may_choose_what_does_not_weaken_the_checks(project):
    project.local_config({"workflows": {"issue-dev": {"inputs": {"worktree": True}}}})
    assert "core/layers" not in project.ah("doctor").findings()


def test_files_refer_to_what_exists(workflow):
    assert not workflow.findings
    assert not workflow.unread()
    assert not workflow.unwritten()
    assert not workflow.last()
    assert not workflow.unnamed("task", "plan", "feedback", "findings", "advice")


def test_stages_in_the_order_of_the_work(workflow):
    assert list(workflow.places) == ["start", "plan", "plan-accept", "implement", "change-accept", "publish",
                                     "review", "fix", "verify", "ready", "finish"]


def test_run_may_skip_the_plan_the_review_and_both_acceptances(workflow):
    assert workflow.optional() == {"plan", "plan-accept", "change-accept", "review"}


def test_round_limit_covers_both_places_of_the_loop(workflow):
    review, fix = workflow.places["review"], workflow.places["fix"]
    assert (review["maxIterations"], fix["maxIterations"]) == (LIMIT, LIMIT)
    assert (review["onFailure"], review["next"], fix["next"]) == ("fix", "verify", "review")
    assert workflow.writers("findings") == {"review"}
    assert workflow.readers("findings")["fix"] == "required"


@pytest.mark.parametrize("work, acceptance", [("plan", "plan-accept"), ("implement", "change-accept")])
def test_findings_of_a_human_return_to_the_work_they_are_about(workflow, work, acceptance):
    asked, done = workflow.places[acceptance], workflow.places[work]
    assert (asked["stage"], asked["onFailure"]) == ("accept", work)
    # После согласия и после разбора значения нет, поэтому замечания не приходят дважды и не доходят до чужой работы.
    assert workflow.stages["accept"]["writes"] == {"feedback": "${{ .steps.reply.output.text }}"}
    stage = workflow.stages[work]
    assert (stage["reads"]["feedback"], stage["writes"]["feedback"]) == ("optional", None)
    assert (asked["maxIterations"], done["maxIterations"]) == (REPLIES, REPLIES)
    assert ".run.attended" in asked["if"]


@pytest.mark.parametrize("stage", ["plan", "implement"])
def test_process_of_a_methodology_gets_the_same_findings_as_the_agent(workflow, stage):
    [wrapped] = [step for step in workflow.stages[stage]["steps"] if "procedure" in step.get("with", {})]
    assert wrapped["with"]["procedure"] == {"from": "${{ .inputs.planner }}", "name": stage}
    assert wrapped["with"]["feedback"] == "${{ .data.feedback }}"
    assert workflow.places[stage]["with"]["planner"] == "${{ .inputs.plan }}"
    assert not {"reviewers", "capability", "parallel"} & wrapped["with"].keys()


def steps(workflow, stage):
    return {step["id"]: step for step in workflow.stages[stage]["steps"]}


def test_text_of_the_plan_reaches_every_step_that_writes_the_code(workflow):
    assert (workflow.writers("plan"), workflow.readers("plan")) == ({"plan"}, {"implement": "optional"})
    work = steps(workflow, "implement")
    assert {work[name]["with"]["plan"] for name in ("implement", "revise", "procedure")} == {"${{ .data.plan }}"}


def test_task_text_has_one_source_and_the_same_form_wherever_it_is_read(workflow):
    assert [name for name, spec in workflow.data["data"].items() if spec.get("kind") == "task"] == ["task"]
    assert workflow.writers("task") == {"start"}
    assert workflow.readers("task") == {
        "start": "optional", "plan": "required", "implement": "required", "review": "optional", "verify": "required"}
    text = '.steps.issue.output.title + "\\n\\n" + .steps.issue.output.body'
    assert text in workflow.stages["start"]["writes"]["task"]
    assert text in workflow.stages["verify"]["writes"]["task-edit"]
    assert text in steps(workflow, "review")["round"]["with"]["task"]
    assert text in steps(workflow, "verify")["same-task"]["switch"][0]["if"]


def test_task_edited_during_the_run_returns_it_to_the_start(workflow):
    first = [step["id"] for step in workflow.stages["verify"]["steps"]][:2]
    assert first == ["issue", "same-task"]
    assert steps(workflow, "verify")["same-task"]["switch"][0]["next"] == "fail"
    # Другое падение этапа запуск не возвращает, а счет заходов сбрасывает только правка человека.
    assert workflow.places["verify"]["onFailure"] == [
        {"if": '${{ .data.task-edit == "human" }}', "next": "start", "resetIterations": True},
        {"if": '${{ .data.task-edit == "kit" }}', "next": "start"}]


def test_requirements_are_collected_on_every_visit_without_a_plan(workflow):
    assert steps(workflow, "implement")["requirements"]["if"] == "${{ .data.plan == null && .data.feedback == null }}"


def test_review_on_its_own_finds_the_issue_and_reads_it(workflow):
    review = steps(workflow, "review")
    assert review["issue"]["uses"] == "tracker.get-issue"
    assert ".data.task == null" in review["issue"]["if"] and ".steps.prepare.output.issue" in review["issue"]["with"]["key"]
    assert not [name for name, spec in workflow.stages["review"]["inputs"].items() if "default" not in spec]
    assert set(workflow.stages["review"]["reads"].values()) == {"optional"}


def test_agent_merges_only_the_head_the_review_approved(workflow):
    assert (workflow.writers("head"), workflow.writers("approved-head")) == ({"ready"}, {"review"})
    assert workflow.stages["review"]["writes"]["approved-head"] == (
        '${{ .steps.verdict.outcome == "success" ? .steps.prepare.output.headSha : null }}')
    ways = steps(workflow, "finish")["merge"]["switch"]
    assert ways == [{"if": (
        '${{ .inputs.merge == "agent" && (.data.approved-head == null || .data.approved-head == .data.head) }}'), "next": "merge-agent"},
                    {"next": "merge-human"}]


def test_advice_of_the_review_reaches_the_step_that_makes_the_change_ready(workflow):
    assert workflow.readers("findings")["ready"] == "optional"
    assert steps(workflow, "ready")["ready"]["with"]["advice"] == "${{ .data.findings }}"


def test_steps_of_the_tracker_need_both_the_tracker_and_the_issue(workflow):
    used = {f"{stage}.{step['id']}": step.get("if", "") for stage, step in workflow.steps() if step.get("uses", "").startswith("tracker.")}
    assert set(used) == {"start.issue", "publish.link-issue", "review.issue", "verify.issue", "finish.after-merge"}
    assert all(".settings.tracker != null" in condition and "issue != null" in condition for condition in used.values())


def test_final_gates_run_in_the_session_only_when_asked_for(workflow):
    assert steps(workflow, "ready")["ready"]["acceptance"][0] == {"gate": "checks", "if": '${{ .inputs.checks == "local" }}'}


def test_run_without_final_gates_does_not_wait_for_the_job_of_the_project(workflow):
    assert steps(workflow, "ready")["ci"]["if"] == '${{ .settings.cicd != null && .inputs.checks != "none" }}'


def test_run_without_a_task_is_refused_before_the_first_step(project):
    result = project.ah("workflow", "run", "issue-dev")
    assert result.refused(2)
    assert "--text" in result.err
    assert project.ah("workflow", "run", "issue-dev", "--text", "Add a file").refused(3)


def test_places_pass_only_parameters_of_the_run_and_the_subject_of_an_acceptance(workflow):
    assert workflow.carried() == {"plan-accept.subject", "change-accept.subject", "publish.accepted"}


# Код 3 - входы и данные приняты, отказывает уже исполнитель этапов.
@pytest.mark.parametrize("skip", ["plan", "accept", "review", "plan,accept,review"])
def test_every_required_value_has_a_source_without_the_optional_places(project, skip):
    result = project.ah("workflow", "run", "issue-dev", "--issue", "7", "--skip", skip)
    assert result.refused(3), result.err


def test_run_takes_flags_that_weaken_the_control_as_arguments(project):
    result = project.ah("workflow", "run", "issue-dev", "--issue", "7", "--merge", "agent", "--checks", "none", "--rounds", "max",
                        "--parallel", "max", "--skill", "port-ui", "--skip", "plan,accept,review")
    assert result.refused(3), result.err


@pytest.mark.parametrize("place, args, code, named", [
    ("review", (), 3, ""),
    ("review", ("--change", "7", "--issue", "PROJ-1"), 3, ""),
    ("plan", (), 2, "--task"),
    ("plan", ("--task", "Add a file"), 3, ""),
    ("implement", ("--task", "Add a file"), 2, "--branch"),
    ("implement", ("--task", "Add a file", "--branch", "task", "--base", "main"), 3, ""),
    ("fix", ("--change", "7", "--branch", "task", "--findings", "all"), 2, "--findings"),
    ("fix", ("--change", "7", "--branch", "task", "--findings", '[{"ruleId": "a/b", "message": {"text": "wrong"}}]'), 3, ""),
])
def test_place_on_its_own_names_the_data_it_lacks(project, place, args, code, named):
    result = project.ah("workflow", "run", "issue-dev", "--stage", place, *args)
    assert result.refused(code), result.err
    assert named in result.err


@pytest.mark.parametrize("name, code", [("plan", 3), ("scheme", 2)])
def test_stage_of_the_project_may_write_the_plan_instead_of_the_built_in_one(project, name, code):
    project.write(".ah/workflows/issue-dev/stages/own-plan/stage.yaml", json.dumps({
        "description": "Plan of the project", "reads": {"task": "required", "feedback": "optional"},
        "writes": {name: "${{ .steps.plan.output.text }}", "feedback": None},
        "steps": [{"id": "plan", "uses": "shell", "with": {"run": "cat plan.md", "env": {"TASK": "${{ .data.task }}", "FEEDBACK": "${{ .data.feedback }}"}}}]}))
    project.config({"workflows": {"issue-dev": {
        "stages": {"plan": {"enabled": False}}, "before": {"plan-accept": [{"id": "own-plan"}]}}}})
    result = project.ah("workflow", "run", "issue-dev", "--issue", "7")
    assert result.refused(code), result.err
    assert ("writes.scheme" in result.err) == (name == "scheme")
