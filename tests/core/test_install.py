"""ah init, ah sync, ah doctor and its core checks, scenario.schema.json."""

import json

# The cached test release is a copy of src/ without the archive checksum lock.json pins, so core/version may fire.
CLEAN = {"core/version"}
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
    assert result.findings() <= CLEAN


def test_sync_agent_adds_extension_to_local_config(project, other_agent):
    assert project.ah("sync", "--agent", "other").code == 0
    local = project.root / ".ah" / "config.local.yaml"
    assert local.exists() and "other" in local.read_text(encoding="utf-8")
    assert "other" not in (project.root / ".ah" / "config.yaml").read_text(encoding="utf-8")


def test_sync_remove_takes_back_what_sync_wrote(project, other_agent):
    assert project.ah("sync", "--agent", "other").code == 0
    assert project.ah("sync", "--remove").code == 0
    local = project.root / ".ah" / "config.local.yaml"
    assert not local.exists() or "other" not in local.read_text(encoding="utf-8")


def test_doctor_on_clean_project_has_no_core_findings(project):
    result = project.ah("doctor")
    assert result.lines()
    assert result.findings() <= CLEAN


def test_doctor_prints_one_line_per_finding(project):
    project.config({"checks": {
        "project/none": {"run": "true", "format": "exit-code", "paths": ["no-such-dir/**"]},
        "project/gone": {"run": "no-such-program-xyz", "format": "exit-code"},
    }})
    result = project.ah("doctor")
    assert result.code == 1
    assert {"core/gate-coverage", "core/gate-tools"} <= result.findings()
    assert all(sum(w.startswith("core/") for w in line.split()) <= 1 for line in result.lines())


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
    assert project.ah("run", "t-needs").refused(2)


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
