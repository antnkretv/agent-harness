"""Action protocol of code extensions, core.api.call, module and extension loading."""

import json

import pytest

from core.api import call, call_each
from tests.conftest import write_extension
from tests.core.conftest import BOTS_FAKE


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


def test_call_reaches_the_named_extension_of_several(in_project):
    from core.registry.calls import acting_as

    other = in_project.fake("bots.other")
    write_extension(other, {**BOTS_FAKE, "id": "bots.other"})
    in_project.config({"bots": [{"path": str(in_project.fake("bots.fake"))}, {"path": str(other)}]})
    in_project.manifest("hub.fake", optional=["bots.parts"])
    for name in ("bots.fake", "bots.other"):
        in_project.reply(name, "parts", {"status": "success", "data": {"parts": [name]}})
    with acting_as("hub.fake"):
        assert call("bots.parts", {}, "bots.other") == {"status": "success", "data": {"parts": ["bots.other"]}}
        assert call("bots.parts", {})["data"] == {"parts": ["bots.fake"]}
        assert call("bots.parts", {}, "bots.absent")["status"] == "error"


@pytest.mark.parametrize(("dirs", "status"), [(["a", "b"], "success"), (["a", None], "error")])
def test_required_setting_of_a_module_is_looked_up_at_each_extension(in_project, second_hub, cached, dirs, status):
    path = cached / "modules/hub/module.json"
    module = json.loads(path.read_text(encoding="utf-8"))
    module |= {"extensions": {"min": 1}, "settings": {"dir": {"type": "string", "required": True}}}
    path.write_text(json.dumps(module), encoding="utf-8")
    paths = [in_project.fake("hub.fake"), second_hub]
    in_project.config({"hub": [{"path": str(path), **({"dir": name} if name else {})} for path, name in zip(paths, dirs, strict=True)]})
    assert call_each("parts", {})["hub"]["status"] == status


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
