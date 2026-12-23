"""Section stack of the config: gate commands belong to the project."""


def test_personal_layer_may_not_change_the_command_of_a_gate(project):
    project.config({"stack": {"use": "node", "test": "false"}, "checks": {"stack.node/test": {}}})
    project.local_config({"stack": {"use": "node", "test": "true"}})
    assert "core/layers" in project.ah("doctor").findings()
    assert project.ah("gate").refused(2)
