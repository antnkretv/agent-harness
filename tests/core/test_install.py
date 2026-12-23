"""ah init, ah doctor and its core checks. ah sync is tested with the module that lays files out, stage 5."""

import json

import pytest

from core.lib import yaml
from tests.core.conftest import write_files


def test_init_without_terminal_and_answers_refuses(bare):
    result = bare.ah("init")
    assert result.refused(2)
    assert "--answer" in result.err
    assert not (bare.root / ".ah" / "lock.json").exists()


def test_init_in_set_up_project_keeps_config_and_runs_doctor(project):
    before = (project.root / ".ah" / "config.yaml").read_text(encoding="utf-8")
    result = project.ah("init")
    assert result.code in (0, 1)
    assert (project.root / ".ah" / "config.yaml").read_text(encoding="utf-8") == before
    assert result.lines()
    assert not result.findings()


ANSWERS = {"mode": "project", "bots": "fake", "board": "none", "language": "en", "preset": "minimal"}


def answers(**extra):
    return [arg for key, value in {**ANSWERS, **extra}.items() for arg in ("--answer", f"{key}={value}")]


def fakes_by_name(bare):
    """Fake extensions in .ah/extensions/ and an origin on the host hub.fake detects: init sees only them."""
    bare.manifest("hub.fake", detect={"remote": "hub.example.com"})
    for name in ("bots.fake", "hub.fake"):
        target = bare.root / ".ah" / "extensions" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        (bare.root / ".fake-ext" / name).rename(target)
    bare.git("remote", "add", "origin", "https://hub.example.com/x.git")


def test_init_with_answers_sets_up_the_project(bare, kit):
    fakes_by_name(bare)
    result = bare.ah("init", *answers())
    assert result.code in (0, 1), result.err
    ah = bare.root / ".ah"
    assert (ah / ".gitignore").exists()
    assert json.loads((ah / "lock.json").read_text(encoding="utf-8"))["kit"] == kit["version"]
    assert "fake" in (ah / "config.yaml").read_text(encoding="utf-8")


def test_init_asks_for_the_extension_of_a_module(bare):
    fakes_by_name(bare)
    given = [arg for key, value in ANSWERS.items() if key != "bots" for arg in ("--answer", f"{key}={value}")]
    result = bare.ah("init", *given)
    assert result.refused(2)
    assert "bots=<plain|fake>" in result.err


@pytest.mark.parametrize("mode, entry", [("project", {"on": ["nightly"]}), ("local", {})])
def test_init_gives_preset_gates_the_labels_of_chosen_modules(bare, mode, entry):
    bare.manifest("hub.fake", gates={"ok": {
        "run": "true", "format": "exit-code", "presets": ["minimal"], "description": "Always passes"}})
    fakes_by_name(bare)
    result = bare.ah("init", *answers(mode=mode, board="paper"))
    assert result.code in (0, 1), result.err
    checks = yaml.load((bare.root / ".ah" / "config.yaml").read_text(encoding="utf-8"))["checks"]
    assert checks["hub.fake/ok"] == entry


@pytest.mark.parametrize("label, found", [("nightly", False), ("nihgtly", True)])
def test_label_without_an_owner_is_config_finding(project, label, found):
    project.config({"board": "paper", "checks": {"board.paper/lines": {"on": label}}})
    assert ("core/config" in project.ah("doctor").findings()) == found


def test_init_with_unknown_question_is_invalid_invocation(bare):
    fakes_by_name(bare)
    assert bare.ah("init", *answers(**{"no-such-question": "1"})).refused(2)
    assert not (bare.root / ".ah" / "lock.json").exists()


def test_doctor_on_clean_project_has_no_core_findings(project):
    result = project.ah("doctor")
    assert result.lines()
    assert not result.findings()


def test_doctor_prints_one_line_per_finding(project):
    project.config({"checks": {
        "project/none": {"run": "true", "format": "exit-code", "paths": ["no-such-dir/**"]},
        "project/gone": {"run": "no-such-program-xyz", "format": "exit-code"},
    }})
    result = project.ah("doctor")
    assert result.code == 1
    assert {"core/gate-coverage", "core/gate-tools"} <= result.findings()
    assert all(sum(w.startswith("core/") for w in line.split()) <= 1 for line in result.lines())


def test_file_in_the_doctor_directory_of_an_owner_is_its_check(project, cached):
    directories = {"core": cached / "core", "hub": cached / "modules" / "hub", "hub.fake": project.fake("hub.fake")}
    for directory in directories.values():
        write_files(directory, {"doctor/new_check.py": "def check(*given):\n    raise ValueError('text')\n"})
    lines = project.ah("doctor").lines()
    assert {f"{owner}/new-check: the check cannot run: ValueError: text" for owner in directories} <= set(lines)


def test_cached_release_sum_differing_from_lock_is_version_finding(project, kit):
    (project.machine.cache / "kit" / kit["version"] / ".sha256").write_text("f" * 64, encoding="utf-8")
    assert "core/version" in project.ah("doctor").findings()


def test_baseline_on_exit_code_format_is_finding(project):
    project.config({"checks": {"project/b": {"run": "true", "format": "exit-code", "baseline": True}}})
    assert "core/baseline-format" in project.ah("doctor").findings()


def test_missing_required_secret_is_finding(project):
    project.manifest("hub.fake", settings={"token": {"required": True}})
    assert "core/secrets" in project.ah("doctor").findings()


def test_upgrade_without_release_source_cannot_check_now(project, tmp_path):
    project.machine.offline(tmp_path)
    lock = (project.root / ".ah" / "lock.json").read_text(encoding="utf-8")
    assert project.ah("upgrade").refused(3)
    assert (project.root / ".ah" / "lock.json").read_text(encoding="utf-8") == lock
