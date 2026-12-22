"""Config layers that a workflow run depends on."""


def test_weaker_check_in_local_layer_is_doctor_finding_and_run_refusal(flow):
    flow.local_config({"checks": {"t-flow/done-file": "off"}})
    doctor = flow.ah("doctor")
    assert doctor.code == 1
    assert "core/layers" in doctor.findings()
    assert flow.ah("workflow", "run", "t-flow").refused(2)


def test_unquoted_off_is_a_string_in_yaml_1_2(flow, kit):
    flow.write(".ah/config.local.yaml", f"schema: {kit['schema']}\nchecks:\n  t-flow/done-file: off\n")
    assert "core/layers" in flow.ah("doctor").findings()
