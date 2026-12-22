"""Action protocol of code extensions, core.api.call, module and extension loading."""

import json

import pytest

from core.api import call


def test_call_without_requires_returns_error(in_project):
    assert call("git.file-url", {"path": "README.md"})["status"] == "error"
    assert not in_project.requests("git.fake")


def test_requires_on_missing_module_is_doctor_finding(project):
    project.manifest("agents.fake", requires=["tracker.get-issue"])
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/requires" in doctor.findings()


@pytest.mark.parametrize("change", [
    {"implements": None},
    {"implements": "no-such-module"},
    {"actions": ["not-in-contract"]},
    {"id": "Bad Id"},
])
def test_extension_outside_schema_or_contract_is_invalid_configuration(project, change):
    project.manifest("git.fake", **change)
    assert project.ah("gate").refused(2)


def test_extension_count_above_module_limit_is_finding(project, second_git):
    project.config({"git": [{"path": str(project.root / ".fake-ext" / "git.fake")}, {"path": str(second_git)}]})
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/required-modules" in doctor.findings()
