"""Parts of the kit: kit.json lists their directories, the core loads each by the same files."""

import json
import shutil

import pytest

from tests.conftest import MODULE_CLI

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


def write(release, files):
    for path, content in files.items():
        target = release / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


@pytest.fixture
def cached(project, kit):
    """The cached release and a writer of its list of parts."""
    release = project.machine.cache / "kit" / kit["version"]

    def parts(names):
        write(release, {"kit.json": {**kit, "parts": names}})

    return release, parts


@pytest.fixture
def probe(cached, kit):
    """The cached release with a part that has a command, a doctor check, a config section and an owner."""
    release, parts = cached
    write(release, {
        "probe/commands.json": {"title": "Probe", "commands": {"probe hello": {
            "usage": "ah probe hello <name>", "description": "Say hello", "runner": "lock", "exit": [0]}}},
        "probe/doctor.json": {"size": {"description": "Size"}},
        "probe/schemas/config.schema.json": {"properties": {"probe": {
            "type": "object", "x-layer": "any", "properties": {"size": {"type": "integer", "default": 3}}}}},
        "probe/cli.py": CLI, "probe/doctor/size.py": DOCTOR, "probe/owners.py": OWNERS,
    })
    parts([*kit["parts"], "probe"])
    return release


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
    write(probe, {file: content})
    result = project.ah("show", "config")
    assert result.refused(3)
    assert file in result.err


def test_missing_part_makes_the_release_unusable(project, cached, kit):
    cached[1]([*kit["parts"], "absent"])
    result = project.ah("gate")
    assert result.refused(3)
    assert "kit.json" in result.err and "absent/" in result.err


def test_release_without_parts_runs_the_commands_of_the_core_and_modules(project, cached, kit, module_cli):
    release, parts = cached
    parts([])
    for directory in (*kit["parts"], "workflows"):
        shutil.rmtree(release / directory)
    project.config({"checks": {"project/ok": {"run": "true", "format": "exit-code"}}})
    assert project.ah("gate").code == 0
    assert not project.ah("doctor").findings()
    assert "git.host git.example.com default" in project.ah("show", "config").lines()
    module_cli(MODULE_CLI)
    project.reply("git.fake", "file-url", {"status": "success", "data": {"url": "https://x"}})
    assert project.ah("git", "show", "link", "README.md", "--token", "t").lines() == ["link=https://x token=t"]
    assert project.ah("workflow", "next").refused(2)
