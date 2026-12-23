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


def test_kinds_that_can_run_have_no_findings(project):
    project.write("scenarios/login.yaml", json.dumps(GOOD))
    assert not findings(project, {"agent": {"scenarios": "scenarios"}})
    assert not findings(project, {"agent": {"scenarios": "https://tests.example.com/shop"}})
    assert not findings(project, {"run": "true", "format": "exit-code"})


@pytest.mark.parametrize("directory", ["./tests/sc", "tests//sc", "br[1]"])
def test_scenario_directory_is_a_path_and_not_a_mask(project, directory):
    project.write(f"{directory}/login.yaml", json.dumps(GOOD))
    assert not findings(project, {"agent": {"scenarios": directory}})


@pytest.mark.parametrize("kind, text", [
    ({"run": "true"}, "format"),
    ({"run": "true", "format": "junit", "agent": {"scenarios": "scenarios"}}, "agent"),
    ({"run": "no-such-program-xyz", "format": "junit"}, "no-such-program-xyz"),
    ({"run": "true", "format": "junit", "env": "stage"}, "stage"),
    ({"agent": {"scenarios": "https://tests.example.com/shop", "tools": ["browser"]}}, "browser"),
    ({"agent": {"scenarios": "no-such-dir"}}, "no-such-dir"),
])
def test_kind_that_cannot_run_is_finding(project, kind, text):
    [line] = findings(project, kind)
    assert text in line


@pytest.mark.parametrize("scenario", [{**GOOD, "steps": []}, {"name": "Login"}, "{"])
def test_scenario_outside_its_type_is_finding(project, scenario):
    project.write("scenarios/login.yaml", scenario if isinstance(scenario, str) else json.dumps(scenario))
    [line] = findings(project, {"agent": {"scenarios": "scenarios"}})
    assert "scenarios/login.yaml" in line


def test_copy_of_the_workflow_checks_with_its_own_code(project):
    assert project.ah("workflow", "eject", "issue-dev").code == 0
    texts = project.root / ".ah" / "workflows" / "issue-dev" / "messages.env"
    texts.write_text(texts.read_text(encoding="utf-8").replace("no scenarios <id>.yaml in %s", "nothing in %s"), encoding="utf-8")
    [line] = findings(project, {"agent": {"scenarios": "no-such-dir"}})
    assert "nothing in no-such-dir" in line
