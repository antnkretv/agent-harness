"""Doctor check of the tests setting of the issue-dev workflow."""

import json

import pytest

GOOD = {"name": "Login", "steps": ["Open the page", "Sign in"], "expected": "Dashboard is shown"}


def findings(project, kind):
    project.config({"workflows": {"issue-dev": {"settings": {"tests": {"e2e": kind}}}}})
    result = project.ah("doctor")
    assert result.lines()
    assert "core/config" not in result.findings() and "engine/config" not in result.findings()
    return [line for line in result.lines() if "issue-dev/tests" in line]


@pytest.mark.parametrize("kind, text", [
    ({"run": "true"}, "format"),
    ({"run": "no-such-program-xyz", "format": "junit"}, "no-such-program-xyz"),
    ({"agent": {"scenarios": "no-such-dir"}}, "no-such-dir"),
])
def test_kind_that_cannot_run_is_finding(project, kind, text):
    [line] = findings(project, kind)
    assert text in line


@pytest.mark.parametrize("scenario", [{**GOOD, "steps": []}, {"name": "Login"}])
def test_scenario_outside_its_type_is_finding(project, scenario):
    project.write("scenarios/login.yaml", json.dumps(scenario))
    [line] = findings(project, {"agent": {"scenarios": "scenarios"}})
    assert "scenarios/login.yaml" in line
