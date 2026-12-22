"""CLI contract of core/commands.json: registered commands, exit codes and output form."""

import json
from pathlib import Path

import pytest

# ah hook never refuses (output.hook), so it is left out of the invalid invocation tests.
COMMANDS = json.loads((Path(__file__).resolve().parents[2] / "src" / "core" / "commands.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("command", sorted(c for c in COMMANDS["commands"] if c != "hook"))
def test_unknown_option_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), "--no-such-option").refused(2)


def test_unknown_command_is_invalid_invocation(project):
    assert project.ah("no-such-command").refused(2)


@pytest.mark.parametrize("command", sorted(c for c, d in COMMANDS["commands"].items() if c != "hook"
                                           and any(a.get("required") for a in d.get("args", {}).values())))
def test_missing_required_argument_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), *(["1"] if command.startswith("requirement") else [])).refused(2)


def test_version_prints_one_line_with_the_release(project, kit):
    result = project.ah("version")
    assert result.code == 0
    assert len(result.lines()) == 1
    assert kit["version"] in result.out


def test_command_outside_project_refuses_with_init_hint(bare):
    result = bare.ah("doctor")
    assert result.refused(2)
    assert "ah init" in result.err
