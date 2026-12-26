"""Action protocol of code extensions, core.api.call, module and extension loading."""

import pytest

from core.api import call, call_each


def test_call_without_requires_returns_error(in_project):
    assert call("hub.file-url", {"path": "README.md"})["status"] == "error"
    assert not in_project.requests("hub.fake")


def test_common_action_is_called_at_every_module_that_declares_it(in_project):
    in_project.config({"board": "paper"})
    in_project.reply("bots.fake", "parts", {"status": "success", "data": {"parts": ["bot"]}})
    assert call_each("parts", {}) == {
        "bots.fake": {"status": "success", "data": {"parts": ["bot"]}},
        "hub": {"status": "success", "data": {"parts": ["hub"]}}}
    in_project.reply("bots.fake", "parts", {"status": "success", "data": {"unknown": 1}})
    assert {name: result["status"] for name, result in call_each("parts", {}).items()} == {
        "bots.fake": "error", "hub": "success"}


def test_requires_on_missing_module_is_doctor_finding(project):
    project.manifest("bots.fake", requires=["board.get-item"])
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/requires" in doctor.findings()


def test_module_of_an_optional_action_may_be_missing(project):
    project.manifest("bots.fake", optional=["board.get-item"])
    assert "core/requires" not in project.ah("doctor").findings()


@pytest.mark.parametrize("change", [
    {"implements": None},
    {"implements": "no-such-module"},
    {"actions": ["not-in-contract"]},
])
def test_extension_outside_schema_or_contract_is_invalid_configuration(project, change):
    project.manifest("hub.fake", **change)
    assert project.ah("gate").refused(2)


def test_extension_count_above_module_limit_is_finding(project, second_hub):
    project.config({"hub": [{"path": str(project.root / ".fake-ext" / "hub.fake")}, {"path": str(second_hub)}]})
    doctor = project.ah("doctor")
    assert doctor.code == 1
    assert "core/required-modules" in doctor.findings()
