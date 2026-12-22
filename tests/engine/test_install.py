"""Doctor findings about workflows."""


def test_input_needing_missing_module_is_finding_and_run_refusal(project):
    project.workflow("t-needs", {
        "inputs": {"plan": {"type": "string", "default": "tracked", "needs": {"tracked": "tracker"}}},
        "steps": [{"id": "a", "uses": "shell", "with": {"run": "true"}}],
    })
    assert "engine/input-needs" in project.ah("doctor").findings()
    assert project.ah("workflow", "run", "t-needs").refused(2)


def test_gate_requiring_hook_events_the_agent_lacks_is_capabilities_finding(reads_gate):
    assert "core/capabilities" in reads_gate.ah("doctor").findings()
