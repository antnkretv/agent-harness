"""What a run of the release workflow refuses before the first step."""

import pytest


@pytest.mark.parametrize("args, named", [
    (("--kind", "rollback", "--version", "1.2.3"), "--environment"),
    (("--kind", "rollback", "--environment", "prod"), "--version"),
    (("--version", "1.2.3-rc.1"), "--version"),
    (("--branch", "release/1.3.0"), "--branch does not work with rc=false"),
])
def test_version_and_environment_are_checked_before_the_first_step(project, args, named):
    result = project.ah("workflow", "run", "release", *args)
    assert result.refused(2)
    assert named in result.err


def test_deploy_on_its_own_checks_the_version_before_the_first_step(project):
    result = project.ah("workflow", "run", "release", "--stage", "deploy", "--environment", "prod", "--mode", "rollback")
    assert result.refused(2)
    assert "--version" in result.err


@pytest.mark.parametrize("file, field, wrong", [
    ("pyproject.toml", "project.version", True), ("pyproject.toml", '^version = "(.+)"$', False), ("package.json", "version", False)])
def test_field_that_cannot_find_the_version_is_finding(project, file, field, wrong):
    project.config({"workflows": {"release": {"settings": {"versionFile": file, "versionField": field}}}})
    assert ("release/version-field" in project.ah("doctor").out) == wrong
