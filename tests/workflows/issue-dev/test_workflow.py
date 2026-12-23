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
    # Задачу ревью берет не выражение, а проверяющий требований из контекста шага.
    assert workflow.unread() == {"review.issue"}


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
