"""Parts of the kit: kit.json lists their directories, the core loads each by the same files."""

import pytest

from tests.core.conftest import write_files

CLI = """\
from core.config import current


def probe_hello(invocation):
    print(invocation.text("name"), current.valid().sourced("probe.size")["value"])
    return 0
"""

DOCTOR = """\
def check(config):
    yield {"ruleId": "probe/size", "message": {"text": f"size is {config.values.at(('probe', 'size'))}"}}
"""

OWNERS = """\
from core.registry.declarations import Owner


def owners(registry, config):
    yield Owner("sample", "sample", registry.release.dir / "probe", {
        "gates": {"ok": {"run": "true", "format": "exit-code"}},
        "labels": ["late"],
        "always": ["sample/ok"],
        "config": {"probe.sample.depth": {"type": "string", "default": "deep", "layer": "project"}},
    })
"""


@pytest.fixture
def parts(cached, kit):
    """Writer of the list of parts of the cached release."""
    return lambda names: write_files(cached, {"kit.json": {**kit, "parts": names}})


@pytest.fixture
def probe(cached, parts, kit):
    """The cached release with a part that has a command, a doctor check, a config section and an owner."""
    write_files(cached, {
        "probe/commands.json": {"title": "Probe", "commands": {"probe hello": {
            "usage": "ah probe hello <name>", "description": "Say hello", "runner": "lock", "exit": [0]}}},
        "probe/doctor.json": {"size": {"description": "Size"}},
        "probe/schemas/config.schema.json": {"properties": {"probe": {
            "type": "object", "x-layer": "any", "properties": {"size": {"type": "integer", "default": 3}}}}},
        "probe/cli.py": CLI, "probe/doctor/size.py": DOCTOR, "probe/owners.py": OWNERS,
    })
    parts([*kit["parts"], "probe"])
    return cached


def test_part_adds_a_command_a_check_a_section_and_an_owner(project, probe):
    project.config({"checks": {"sample/ok": {"on": "late"}}})
    assert project.ah("probe", "hello", "Ann").lines() == ["Ann 3"]
    assert "Probe:" in project.ah("--help").lines()
    assert "probe/size: size is 3" in project.ah("doctor").lines()
    assert "probe.sample.depth deep default" in project.ah("show", "config").lines()
    assert project.ah("gate", "sample/ok").code == 0


def test_personal_layer_may_not_change_what_an_owner_leaves_to_the_project(project, probe):
    project.local_config({"probe": {"sample": {"depth": "flat"}}})
    assert project.ah("gate").refused(2)
    project.local_config({"checks": {"sample/ok": {}}})
    assert project.ah("gate").refused(2)


@pytest.mark.parametrize("file, content", [
    ("probe/schemas/config.schema.json", {"properties": {"language": {"type": "string"}}}),
    ("probe/schemas/config.schema.json", {"title": "Twice"}),
    ("probe/schemas/config.schema.json", "{"),
    ("probe/commands.json", {"commands": {}}),
    ("probe/commands.json", {"title": "Probe", "commands": {"doctor all": {
        "usage": "ah doctor all", "description": "Taken word", "runner": "lock", "exit": [0]}}}),
])
def test_damaged_part_makes_the_release_unusable(project, probe, file, content):
    write_files(probe, {file: content})
    result = project.ah("show", "config")
    assert result.refused(3)
    assert file in result.err


def test_missing_part_makes_the_release_unusable(project, parts, kit):
    parts([*kit["parts"], "absent"])
    result = project.ah("gate")
    assert result.refused(3)
    assert "kit.json" in result.err and "absent/" in result.err
