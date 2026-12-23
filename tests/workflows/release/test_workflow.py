"""Declaration of the release workflow: files, what a run refuses, deploy of every kind of version and the failure path."""

import pytest


def test_files_refer_to_what_exists(workflow):
    assert not workflow.findings
    assert not workflow.unread()
    assert not workflow.unwritten()
    assert not workflow.carried()
    assert not workflow.last()


def test_inputs_that_name_the_task(workflow):
    assert workflow.names() == {"version", "kind", "rc"}


def test_failure_of_a_stage_is_reported_and_fails_the_run(workflow):
    after_cut = ["checks", "merge", "deploy", "back-merge"]
    assert {workflow.places[name]["onFailure"] for name in after_cut} == {"failed"}
    assert (workflow.places["finished"]["next"], workflow.places["failed"]["next"]) == ("end", "fail")


def test_deploy_takes_releases_prereleases_and_rollbacks(workflow):
    modes = workflow.stages["deploy"]["inputs"]["mode"]["enum"]
    assert modes == ["release", "prerelease", "rollback"]
    assert all(f'"{mode}"' in workflow.places["deploy"]["with"]["mode"] for mode in modes)


def test_checks_wait_with_a_deadline_and_ask_for_a_fix(workflow):
    steps = {step["id"]: step for step in workflow.stages["checks"]["steps"]}
    assert steps["fixed"]["with"]["deadline"] and steps["fixed"]["next"] == "head"
    assert steps["request-fix"]["with"]["type"] == "release.checks/fix.requested"


def test_failed_checks_wait_for_a_human_without_a_tracker(workflow):
    steps = {step["id"]: step for step in workflow.stages["checks"]["steps"]}
    assert {steps[name]["if"] for name in ("fix-issue", "request-fix")} == {"${{ .settings.tracker != null }}"}


def test_every_failure_of_a_rollback_is_reported_with_its_reason(workflow):
    steps = {step["id"]: step for step in workflow.stages["deploy"]["steps"]}
    failing = {name for name, step in steps.items() if step.get("onFailure") == "failed"}
    assert failing == {"check-version", "run-job", "run-command"}
    reason = steps["rollback-failed"]["with"]["data"]["reason"]
    assert all(f".steps.{name}.cause" in reason for name in failing)


def test_events_of_the_outcome(workflow):
    assert workflow.emitted() == {
        "release/release.finished", "release/release.failed", "release.checks/fix.requested",
        "release.deploy/rollback.finished", "release.deploy/rollback.failed"}


def test_failure_names_the_place_the_step_and_the_reason(workflow):
    assert workflow.data["data"]["failure"]["kind"] == "failure"
    assert workflow.stages["failed"]["reads"]["failure"] == "required"
    [emit] = workflow.stages["failed"]["steps"]
    given = emit["with"]["data"]
    assert ".data.failure.place" in given["step"] and ".data.failure.step" in given["step"]
    assert given["reason"] == "${{ .data.failure.reason }}"


def test_command_of_the_deploy_gets_the_version_the_ref_and_the_mode(workflow):
    [command] = [step for step in workflow.stages["deploy"]["steps"] if step["id"] == "run-command"]
    assert command["with"]["env"].keys() == {"AH_VERSION", "AH_REF", "AH_MODE"}


# Код 3 - входы приняты, отказывает уже исполнитель этапов.
@pytest.mark.parametrize("args, code, named", [
    (("--kind", "rollback"), 2, "--version"),
    (("--kind", "rollback", "--version", "1.2.3"), 2, "--environment"),
    (("--kind", "rollback", "--environment", "prod"), 2, "--version"),
    (("--kind", "rollback", "--version", "1.2.3-rc.1", "--environment", "prod"), 3, ""),
    (("--version", "1.2.3-rc.1"), 2, "--version"),
    (("--kind", "hotfix", "--version", "1.2.3-rc.1"), 2, "--version"),
    (("--version", "1.2.3"), 3, ""),
    ((), 3, ""),
])
def test_version_and_environment_are_checked_before_the_first_step(project, args, code, named):
    result = project.ah("workflow", "run", "release", *args)
    assert result.refused(code), result.err
    assert named in result.err


@pytest.mark.parametrize("args, code, named", [
    (("--environment", "prod", "--mode", "rollback"), 2, "--version"),
    (("--environment", "prod", "--mode", "rollback", "--version", ""), 2, "--version"),
    (("--mode", "rollback", "--version", "1.2.3"), 2, "--environment"),
    (("--environment", "prod", "--mode", "rollback", "--version", "1.2.3-rc.1"), 3, ""),
    (("--environment", "prod", "--mode", "release", "--version", "1.2.3-rc.1"), 2, "--version"),
    (("--environment", "prod", "--mode", "prerelease", "--version", "1.2.3"), 2, "--version"),
    (("--environment", "prod", "--version", "1.2.3"), 3, ""),
])
def test_deploy_on_its_own_checks_the_version_before_the_first_step(project, args, code, named):
    result = project.ah("workflow", "run", "release", "--stage", "deploy", *args)
    assert result.refused(code), result.err
    assert named in result.err


def test_prerelease_reports_no_change_as_a_number(workflow):
    assert workflow.data["data"]["change"]["type"] == "int"
    assert workflow.stages["finished"]["reads"]["change"] == "optional"
    [emit] = workflow.stages["finished"]["steps"]
    assert emit["with"]["data"]["change"] == "${{ .data.change != null ? .data.change : 0 }}"
