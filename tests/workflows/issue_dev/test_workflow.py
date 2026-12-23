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
    assert not workflow.last()
    assert not workflow.unnamed("task", "plan-text", "feedback", "findings", "advice")


def test_stages_in_the_order_of_the_work(workflow):
    assert list(workflow.places) == ["start", "plan", "plan-accept", "implement", "change-accept", "publish",
                                     "review", "fix", "verify", "ready", "finish"]


def test_run_may_skip_the_plan_the_review_and_both_acceptances(workflow):
    assert workflow.optional() == {"plan", "plan-accept", "change-accept", "review"}


def test_round_limit_covers_both_places_of_the_loop(workflow):
    review, fix = workflow.places["review"], workflow.places["fix"]
    assert (review["maxIterations"], fix["maxIterations"]) == (LIMIT, LIMIT)
    assert (review["onFailure"], review["next"], fix["next"]) == ("fix", "verify", "review")
    assert fix["with"]["findings"] == "${{ .stages.review.output.findings }}"


@pytest.mark.parametrize("work, acceptance", [("plan", "plan-accept"), ("implement", "change-accept")])
def test_findings_of_a_human_return_to_the_work_they_are_about(workflow, work, acceptance):
    asked, done = workflow.places[acceptance], workflow.places[work]
    assert (asked["stage"], asked["onFailure"]) == ("accept", work)
    assert done["with"]["feedback"] == f"${{{{ .stages.{acceptance}.output.text }}}}"
    assert (asked["maxIterations"], done["maxIterations"]) == (REPLIES, REPLIES)
    assert ".run.attended" in asked["if"]


@pytest.mark.parametrize("stage", ["plan", "implement"])
def test_process_of_a_methodology_gets_the_same_findings_as_the_agent(workflow, stage):
    [wrapped] = [step for step in workflow.stages[stage]["steps"] if "procedure" in step.get("with", {})]
    assert wrapped["with"]["procedure"] == {"from": "${{ .inputs.plan }}", "name": stage}
    assert wrapped["with"]["feedback"] == "${{ .inputs.feedback }}"
    assert not {"reviewers", "capability", "parallel"} & wrapped["with"].keys()


def steps(workflow, stage):
    return {step["id"]: step for step in workflow.stages[stage]["steps"]}


def test_text_of_the_plan_reaches_every_step_that_writes_the_code(workflow):
    assert workflow.places["implement"]["with"]["plan-text"] == "${{ .stages.plan.output.plan }}"
    work = steps(workflow, "implement")
    assert {work[name]["with"]["plan-text"] for name in ("implement", "revise", "procedure")} == {"${{ .inputs.plan-text }}"}


def test_task_text_has_one_source_and_the_same_form_wherever_it_is_read(workflow):
    assert workflow.data["task"] == "${{ .stages.start.output.task }}"
    taking = {name for name, place in workflow.places.items() if place.get("with", {}).get("task") == workflow.data["task"]}
    assert taking == {"plan", "implement", "review", "verify"}
    text = '.steps.issue.output.title + "\\n\\n" + .steps.issue.output.body'
    assert text in workflow.stages["start"]["outputs"]["task"]
    assert text in steps(workflow, "review")["round"]["with"]["task"]
    assert text in steps(workflow, "verify")["same-task"]["switch"][0]["if"]


def test_task_edited_during_the_run_returns_it_to_the_start(workflow):
    first = [step["id"] for step in workflow.stages["verify"]["steps"]][:2]
    assert first == ["issue", "same-task"]
    assert steps(workflow, "verify")["same-task"]["switch"][0]["next"] == "fail"
    assert workflow.places["verify"]["onFailure"] == "start"


def test_requirements_are_collected_on_every_visit_without_a_plan(workflow):
    assert steps(workflow, "implement")["requirements"]["if"] == '${{ .inputs.plan-text == "" && .inputs.feedback == "" }}'


def test_review_on_its_own_finds_the_issue_and_reads_it(workflow):
    review = steps(workflow, "review")
    assert review["issue"]["uses"] == "tracker.get-issue"
    assert '.inputs.task == ""' in review["issue"]["if"] and ".steps.prepare.output.issue" in review["issue"]["with"]["key"]
    assert not [name for name, spec in workflow.stages["review"]["inputs"].items() if "default" not in spec]


def test_agent_merges_only_the_head_the_review_approved(workflow):
    given = workflow.places["finish"]["with"]
    assert given["head"] == "${{ .stages.ready.output.head }}"
    assert ".stages.review.output.approvedHead : .stages.ready.output.head" in given["approved"]
    ways = steps(workflow, "finish")["merge"]["switch"]
    assert ways == [{"if": '${{ .inputs.merge == "agent" && .inputs.head == .inputs.approved }}', "next": "merge-agent"},
                    {"next": "merge-human"}]


def test_advice_of_the_review_reaches_the_step_that_makes_the_change_ready(workflow):
    assert workflow.places["ready"]["with"]["advice"] == "${{ .stages.review.output.findings }}"
    assert steps(workflow, "ready")["ready"]["with"]["advice"] == "${{ .inputs.advice }}"
