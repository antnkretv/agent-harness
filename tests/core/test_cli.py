"""CLI contract of commands.json of every part: registered commands, exit codes and output form."""

import json

import pytest

from tests.conftest import COMMANDS, MODULE_CLI

# ah hook never refuses (output.hook), so it is left out of the invalid invocation tests.


@pytest.mark.parametrize("command", sorted(c for c in COMMANDS if c != "hook"))
def test_unknown_option_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), "--no-such-option").refused(2)


# Commands of workflow runs and modules have no names without the prefix of their owner.
@pytest.mark.parametrize("command", ["no-such-command", "next", "check", "workflow", "cicd no-such-command"])
def test_unknown_command_is_invalid_invocation(project, command):
    assert project.ah(*command.split()).refused(2)


@pytest.mark.parametrize("command", sorted(c for c, d in COMMANDS.items() if c != "hook"
                                           and any(a.get("required") for a in d.get("args", {}).values())))
def test_missing_required_argument_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), *(["1"] if command.startswith("workflow requirement") else [])).refused(2)


def test_version_prints_one_line_with_the_release(project, kit):
    result = project.ah("version")
    assert result.code == 0
    assert len(result.lines()) == 1
    assert kit["version"] in result.out


def test_command_outside_project_refuses_with_init_hint(bare):
    result = bare.ah("doctor")
    assert result.refused(2)
    assert "ah init" in result.err


def test_module_command_runs_its_cli_and_hides_secrets(project, module_cli):
    module_cli(MODULE_CLI)
    project.reply("git.fake", "file-url", {"status": "success", "data": {"url": "https://x/s3cret/README.md"}})
    result = project.ah("git", "show", "link", "README.md", "--token", "s3cret", env={"AH_FAKE_TOKEN": "s3cret"})
    assert result.code == 1
    assert [request["input"] for request in project.requests("git.fake", "file-url")] == [{"path": "README.md"}]
    assert len(result.lines()) == 1 and result.out.startswith("link=https://x/")
    assert "s3cret" not in result.out


def test_module_command_refuses_arguments_outside_its_usage(project, module_cli):
    module_cli(MODULE_CLI)
    assert project.ah("git", "show", "link", "README.md").refused(2)


def test_module_cli_may_parse_arguments_itself(project, module_cli):
    module_cli(MODULE_CLI)
    assert project.ah("git", "echo", "-n", "a=1", "--", "--b").lines() == ["-n|a=1|--|--b"]


@pytest.mark.parametrize("text", ["x = 1 / 0", "", "def show_link(command): raise KeyError(command.usage)"])
def test_broken_module_cli_breaks_only_its_commands(project, module_cli, text):
    module_cli(text)
    assert project.ah("git", "show", "link", "README.md", "--token", "t").refused(3)
    assert project.ah("gate").code == 0
    assert project.ah("doctor").err == ""
