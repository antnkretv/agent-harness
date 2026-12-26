"""ah agents hook outside a run and ah agents add."""

import json

SILENT = (0, "", "")


def hook(project, *args, **kwargs):
    payload = json.dumps({"agent": "fake", "session": "s1", "event": "stop"})
    result = project.ah("agents", "hook", *args, input=payload, **kwargs)
    return result.code, result.out, result.err


def test_outside_run_hook_is_silent(project):
    assert hook(project, "fake", "stop") == SILENT


def test_hook_without_the_yaml_library_is_silent(project, tmp_path):
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "yaml.py").write_text("raise ImportError('no yaml')", encoding="utf-8")
    env = {"PYTHONPATH": str(tmp_path / "lib")}
    assert project.ah("gate", env=env).refused(3)
    assert hook(project, "fake", "stop", env=env) == SILENT


def test_add_keeps_agents_of_the_project(project, agent_files):
    assert project.ah("agents", "add", "cursor").code == 0
    shown = project.ah("show", "config").lines()
    assert {"agents.fake.use fake project", "agents.cursor.use cursor local"} <= set(shown)


def test_add_lays_out_files_of_the_agent(project, agent_files):
    result = project.ah("agents", "add", "cursor")
    assert (result.code, result.err) == (0, "")
    assert agent_files.read_text(encoding="utf-8").split() == ["agents.fake", "agents.cursor"]
