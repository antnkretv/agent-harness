"""The kit as a whole: examples of configs and a release without its parts."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from core.api import config
from tests.conftest import KIT, SRC
from tests.core.test_boundaries import WORKFLOW_PACKAGES, imports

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
    base = {"checks": {"project/ok": {"run": "true", "format": "exit-code"}}}
    project.config({**base, "tools": {"ctx": {"kind": "mcp", "run": "ctx-mcp"},
                                      "cs": {"kind": "lsp", "run": "csharp-ls", "paths": ["**/*.cs"]}}})
    assert project.ah("gate").code == 0
    assert not project.ah("doctor").findings()
    assert "git.host git.example.com default" in project.ah("show", "config").lines()
    assert project.ah("agents", "add", "cursor").code == 0
    assert project.ah("workflow", "next").refused(2)
    project.config({**base, "cicd": {"use": "github-actions", "triggers": {
        "review": {"on": "label", "label": "go", "workflow": "t-flow", "stage": "review"}}}})
    assert project.ah("gate").code == 0


# Without the engine a module may have keys of the engine, with it an unknown key is a mistake.
@pytest.mark.parametrize("declaration", ["engine/events.json", "modules/git/module.json"])
def test_cached_release_with_declaration_outside_schema_cannot_run(project, kit, declaration):
    path = project.machine.cache / "kit" / kit["version"] / declaration
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "unknown-key": 1}), encoding="utf-8")
    assert project.ah("workflow", "next").refused(3)


def test_third_party_library_is_imported_only_by_its_wrapper():
    known = {"core", *KIT["parts"], "modules", *WORKFLOW_PACKAGES, *sys.stdlib_module_names}
    assert {path.relative_to(SRC).as_posix() for path in SRC.rglob("*.py") for name in imports(path)
            if name.partition(".")[0] not in known} == {"core/lib/yaml.py"}
