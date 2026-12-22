"""CLI contract of commands.json of the engine: registered commands and invalid invocations."""

import pytest

from tests.conftest import commands

COMMANDS = commands("engine")


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_unknown_option_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), "--no-such-option").refused(2)


# Commands of workflow runs have no names without the prefix.
@pytest.mark.parametrize("command", ["next", "workflow", "workflow no-such-command"])
def test_unknown_command_is_invalid_invocation(project, command):
    assert project.ah(*command.split()).refused(2)


@pytest.mark.parametrize("command", sorted(c for c, d in COMMANDS.items()
                                           if any(a.get("required") for a in d.get("args", {}).values())))
def test_missing_required_argument_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), *(["1"] if command.startswith("workflow requirement") else [])).refused(2)


@pytest.mark.parametrize("args", [("--no-such", "x"), ("--mode", "slow"), ("--issue", "7")])
def test_run_refuses_an_input_the_workflow_does_not_take(project, args):
    project.workflow("t-modes", {"inputs": {"mode": {"type": "string", "default": "fast", "enum": ["fast", "full"]}},
                                 "steps": [{"id": "a", "uses": "shell", "with": {"run": "true"}}]})
    result = project.ah("workflow", "run", "t-modes", *args)
    assert result.refused(2)
    assert args[0] in result.err
