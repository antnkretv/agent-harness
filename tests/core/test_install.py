"""ah init, ah doctor and its core checks, scenario.schema.json. ah sync is tested with the agents module, stage 5."""

import json

E2E = {"tests": {"kinds": {"e2e": {"agent": {"scenarios": "scenarios"}}}}}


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


ANSWERS = {"mode": "project", "agents": "fake", "tracker": "none", "language": "en", "preset": "minimal",
           "methodology": "none"}


def answers(**extra):
    return [arg for key, value in {**ANSWERS, **extra}.items() for arg in ("--answer", f"{key}={value}")]


def fakes_by_name(bare):
    """Fake extensions in .ah/extensions/ and an origin on the host git.fake detects: init sees only them."""
    bare.manifest("git.fake", detect={"remote": "git.example.com"})
    for name in ("agents.fake", "git.fake"):
        target = bare.root / ".ah" / "extensions" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        (bare.root / ".fake-ext" / name).rename(target)
    bare.git("remote", "add", "origin", "https://git.example.com/x.git")


def test_init_with_answers_sets_up_the_project(bare, kit):
    fakes_by_name(bare)
    result = bare.ah("init", *answers())
    assert result.code in (0, 1), result.err
    ah = bare.root / ".ah"
    assert (ah / ".gitignore").exists()
    assert json.loads((ah / "lock.json").read_text(encoding="utf-8"))["kit"] == kit["version"]
    assert "fake" in (ah / "config.yaml").read_text(encoding="utf-8")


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


def test_cached_release_sum_differing_from_lock_is_version_finding(project, kit):
    (project.machine.cache / "kit" / kit["version"] / ".sha256").write_text("f" * 64, encoding="utf-8")
    assert "core/version" in project.ah("doctor").findings()


def test_baseline_on_exit_code_format_is_finding(project):
    project.config({"checks": {"project/b": {"run": "true", "format": "exit-code", "baseline": True}}})
    assert "core/baseline-format" in project.ah("doctor").findings()


def test_missing_required_secret_is_finding(project):
    project.manifest("git.fake", settings={"token": {"required": True}})
    assert "core/secrets" in project.ah("doctor").findings()


def test_input_needing_missing_module_is_finding_and_run_refusal(project):
    project.workflow("t-needs", {
        "inputs": {"plan": {"type": "string", "default": "tracked", "needs": {"tracked": "tracker"}}},
        "steps": [{"id": "a", "uses": "shell", "with": {"run": "true"}}],
    })
    assert "core/input-needs" in project.ah("doctor").findings()
    assert project.ah("workflow", "run", "t-needs").refused(2)


def test_gate_requiring_hook_events_the_agent_lacks_is_capabilities_finding(reads_gate):
    assert "core/capabilities" in reads_gate.ah("doctor").findings()


def test_reference_to_missing_file_is_config_finding(project):
    project.config({"tests": {"kinds": {"e2e": {"agent": {"scenarios": "no-such-dir"}}}}})
    assert "core/config" in project.ah("doctor").findings()


def test_scenario_outside_schema_is_config_finding(project):
    project.config(E2E)
    project.write("scenarios/login.yaml", json.dumps({"name": "Login", "steps": [], "expected": "ok"}))
    assert "core/config" in project.ah("doctor").findings()


def test_valid_scenario_passes(project):
    project.config(E2E)
    project.write("scenarios/login.yaml", json.dumps(
        {"name": "Login", "steps": ["Open the page", "Sign in"], "expected": "Dashboard is shown"}))
    result = project.ah("doctor")
    assert result.lines()
    assert "core/config" not in result.findings()


def test_upgrade_without_release_source_cannot_check_now(project, tmp_path):
    project.machine.offline(tmp_path)
    lock = (project.root / ".ah" / "lock.json").read_text(encoding="utf-8")
    assert project.ah("upgrade").refused(3)
    assert (project.root / ".ah" / "lock.json").read_text(encoding="utf-8") == lock
