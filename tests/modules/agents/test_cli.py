"""ah agents hook outside a run and ah agents add."""

import json

import pytest

SILENT = (0, "", "")


def hook(project, *args, **kwargs):
    payload = json.dumps({"agent": "fake", "session": "s1", "event": "stop"})
    result = project.ah("agents", "hook", *args, input=payload, **kwargs)
    return result.code, result.out, result.err


def test_outside_run_hook_is_silent(project):
    assert hook(project, "fake", "stop") == SILENT


def test_hook_without_cached_release_is_silent(project):
    project.lock(kit="9.9.9")
    assert hook(project, "fake", "stop") == SILENT


@pytest.mark.parametrize("args", [(), ("fake",), ("fake", "stop", "extra"), ("fake", "stop", "--no-such-option")])
def test_hook_with_bad_arguments_is_silent(project, args):
    assert hook(project, *args) == SILENT


@pytest.mark.parametrize("file", ["kit.json", "core/commands.json", "modules/agents/module.json"])
def test_hook_of_damaged_release_is_silent(project, kit, file):
    (project.machine.cache / "kit" / kit["version"] / file).write_text("{", encoding="utf-8")
    assert hook(project, "fake", "stop") == SILENT


def test_hook_in_a_project_with_broken_config_is_silent(project):
    project.write(".ah/config.yaml", "schema: [")
    assert hook(project, "fake", "stop") == SILENT


def test_hook_without_the_yaml_library_is_silent(project, tmp_path):
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "yaml.py").write_text("raise ImportError('no yaml')", encoding="utf-8")
    env = {"PYTHONPATH": str(tmp_path / "lib")}
    assert project.ah("gate", env=env).refused(3)
    assert hook(project, "fake", "stop", env=env) == SILENT


def test_hook_outside_a_repository_is_silent(machine, tmp_path):
    result = machine.ah("agents", "hook", "fake", "stop", cwd=tmp_path)
    assert (result.code, result.out, result.err) == SILENT


def test_add_keeps_agents_of_the_project(project, agent_files):
    assert project.ah("agents", "add", "cursor").code == 0
    shown = project.ah("show", "config").lines()
    assert {"agents.fake.use fake project", "agents.cursor.use cursor local"} <= set(shown)


def test_add_lays_out_files_of_the_agent(project, agent_files):
    result = project.ah("agents", "add", "cursor")
    assert (result.code, result.err) == (0, "")
    assert agent_files.read_text(encoding="utf-8").split() == ["agents.fake", "agents.cursor"]


def test_add_of_unknown_agent_is_refused(project):
    result = project.ah("agents", "add", "none-such")
    assert result.refused(2)
    assert "none-such" in result.err
