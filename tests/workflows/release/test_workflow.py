"""Declaration of the release workflow: files, deploy of every kind of version and the failure path."""


def test_files_refer_to_what_exists(workflow):
    assert not workflow.findings
    assert not workflow.unread()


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


def test_events_of_the_outcome(workflow):
    assert workflow.emitted() == {
        "release/release.finished", "release/release.failed", "release.checks/fix.requested",
        "release.deploy/rollback.finished", "release.deploy/rollback.failed"}
