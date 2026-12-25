"""Doctor findings about workflows."""


def test_input_needing_missing_module_is_finding_and_run_refusal(project):
    project.workflow("t-needs", {"main": [{"id": "a", "uses": "shell", "with": {"run": "true"}}]},
                     inputs={"plan": {"type": "string", "default": "tracked", "needs": {"tracked": "tracker"}}})
    assert "engine/input-needs" in project.ah("doctor").findings()
    assert project.ah("workflow", "run", "t-needs").refused(2)
