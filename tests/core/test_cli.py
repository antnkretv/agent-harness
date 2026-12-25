"""CLI contract of commands.json of the core and commands of modules: exit codes and output form."""

import pytest

from core.api import cli
from core.lib.refusal import Refusal
from tests.core.conftest import write_files


@pytest.mark.parametrize("command", ["version", "gate"])
def test_unknown_option_is_invalid_invocation(project, command):
    assert project.ah(command, "--no-such-option").refused(2)


# Commands of parts and modules have no names without the prefix of their owner.
@pytest.mark.parametrize("command", ["next", "unit", "hub no-such-command"])
def test_unknown_command_is_invalid_invocation(project, command):
    assert project.ah(*command.split()).refused(2)


def test_version_prints_one_line_with_the_release(project, kit):
    result = project.ah("version")
    assert result.code == 0
    assert len(result.lines()) == 1
    assert kit["version"] in result.out


def test_command_outside_project_refuses_with_init_hint(bare):
    result = bare.ah("doctor")
    assert result.refused(2)
    assert "ah init" in result.err


def test_module_command_runs_its_cli_and_hides_secrets(project):
    project.reply("hub.fake", "file-url", {"status": "success", "data": {"url": "https://x/s3cret/README.md"}})
    result = project.ah("hub", "show", "link", "README.md", "--token", "s3cret", env={"AH_FAKE_TOKEN": "s3cret"})
    assert result.code == 1
    assert [request["input"] for request in project.requests("hub.fake", "file-url")] == [{"path": "README.md"}]
    assert len(result.lines()) == 1 and result.out.startswith("link=https://x/")
    assert "s3cret" not in result.out


def test_module_command_refuses_arguments_outside_its_usage(project):
    assert project.ah("hub", "show", "link", "README.md").refused(2)


def test_module_cli_may_parse_arguments_itself(project):
    assert project.ah("hub", "echo", "-n", "a=1", "--", "--b").lines() == ["-n|a=1|--|--b"]


@pytest.mark.parametrize("command, file, others", [
    (["hub", "show", "link", "README.md", "--token", "t"], "modules/hub/commands/show/link.py", [["hub", "echo"], ["doctor"]]),
    (["gate"], "core/commands/gate.py", [["hub", "echo"], ["unit", "next"], ["doctor"]]),
], ids=["module", "core"])
def test_broken_file_of_a_command_breaks_only_this_command(project, cached, command, file, others):
    write_files(cached, {file: "x = 1 / 0"})
    assert project.ah(*command).refused(3)
    assert command == ["gate"] or project.ah("gate").code == 0
    assert [project.ah(*other).err for other in others] == [""] * len(others)


@pytest.mark.parametrize("break_it", [
    lambda project: project.lock(kit="9.9.9"),
    lambda project: project.write(".ah/config.yaml", "schema: ["),
], ids=["no release", "broken config"])
def test_silent_command_hides_refusals_and_others_do_not(project, break_it):
    break_it(project)
    result = project.ah("bots", "ping")
    assert (result.code, result.out, result.err) == (0, "", "")
    assert project.ah("bots", "add").code != 0


USAGE = "ah show [--id <id> | --take <number>]"


def test_alternatives_of_the_usage_exclude_each_other():
    with pytest.raises(Refusal, match="--id and --take"):
        cli.parse(cli.Command(USAGE, ("--id", "1", "--take", "2")))
