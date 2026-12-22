"""The kit as a whole: examples of configs and a release without its parts."""

import json
import shutil
from pathlib import Path

import pytest

from core.api import config

SPEC = Path(__file__).resolve().parents[1] / "docs" / "maintainers" / "spec"


@pytest.mark.parametrize("example", sorted(p.parent.parent.name for p in (SPEC / "project").glob("*/.ah/config.yaml")))
def test_spec_project_configs_pass_schema(in_project, example):
    shutil.copy(SPEC / "project" / example / ".ah" / "config.yaml", in_project.root / ".ah" / "config.yaml")
    assert config.effective()


def test_spec_machine_and_local_configs_pass_schema(in_project):
    shutil.copy(SPEC / "project" / "github" / ".ah" / "config.yaml", in_project.root / ".ah" / "config.yaml")
    shutil.copy(SPEC / "machine" / ".ah" / "config.local.yaml", in_project.root / ".ah" / "config.local.yaml")
    in_project.machine.config.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(SPEC / "machine" / "config.yaml", in_project.machine.config)
    effective = config.effective()
    assert effective["mirror"]["source"] == "machine"
    assert effective["engine.limits.maxIterations"] == {
        "value": 2, "source": "local", "file": str(in_project.root / ".ah" / "config.local.yaml")}


def test_release_without_parts_runs_the_commands_of_the_core_and_modules(project, kit, agent_files):
    release = project.machine.cache / "kit" / kit["version"]
    (release / "kit.json").write_text(json.dumps({**kit, "parts": []}), encoding="utf-8")
    for directory in (*kit["parts"], "workflows"):
        shutil.rmtree(release / directory)
    project.config({"checks": {"project/ok": {"run": "true", "format": "exit-code"}}})
    assert project.ah("gate").code == 0
    assert not project.ah("doctor").findings()
    assert "git.host git.example.com default" in project.ah("show", "config").lines()
    assert project.ah("agents", "add", "cursor").code == 0
    assert project.ah("workflow", "next").refused(2)


# Without the engine a module may have keys of the engine, with it an unknown key is a mistake.
@pytest.mark.parametrize("declaration", ["engine/events.json", "modules/git/module.json"])
def test_cached_release_with_declaration_outside_schema_cannot_run(project, kit, declaration):
    path = project.machine.cache / "kit" / kit["version"] / declaration
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "unknown-key": 1}), encoding="utf-8")
    assert project.ah("workflow", "next").refused(3)
