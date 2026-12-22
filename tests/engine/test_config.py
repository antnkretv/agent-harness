"""Config layers that a workflow run depends on."""

import pytest


def test_weaker_check_in_local_layer_is_doctor_finding_and_run_refusal(flow):
    flow.local_config({"checks": {"t-flow/done-file": "off"}})
    doctor = flow.ah("doctor")
    assert doctor.code == 1
    assert "core/layers" in doctor.findings()
    assert flow.ah("workflow", "run", "t-flow").refused(2)


@pytest.mark.parametrize("extra", [
    {"engine": {"limits": {"maxIterations": 0}}}, {"engine": {"unknown": 1}}, {"roles": {"developer": {"mode": "robot"}}},
])
def test_section_of_the_engine_outside_its_schema_is_refused(flow, extra):
    flow.config(extra)
    assert flow.ah("show", "config").refused(2)


def test_unquoted_off_is_a_string_in_yaml_1_2(flow, kit):
    flow.write(".ah/config.local.yaml", f"schema: {kit['schema']}\nchecks:\n  t-flow/done-file: off\n")
    assert "core/layers" in flow.ah("doctor").findings()


@pytest.mark.parametrize("section", [
    {"steps": {"work": {"enabled": False}}},
    {"steps": {"work": {"maxIterations": 99}}},
    {"after": {"work": [{"id": "extra", "uses": "shell", "with": {"run": "true"}}]}},
    {"inputs": {"strict": "no"}},
])
def test_personal_layer_may_not_change_steps_and_project_inputs(flow, section):
    flow.workflow("t-strict", {
        "inputs": {"strict": {"type": "string", "default": "yes", "layer": "project"}, "note": "string"},
        "steps": [{"id": "work", "uses": "shell", "with": {"run": "true"}}],
    })
    flow.local_config({"workflows": {"t-strict": {"inputs": {"note": "personal"}}}})
    assert "core/layers" not in flow.ah("doctor").findings()
    flow.local_config({"workflows": {"t-strict": section}})
    assert "core/layers" in flow.ah("doctor").findings()
    assert flow.ah("workflow", "run", "t-strict").refused(2)
