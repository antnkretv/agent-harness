"""CLI contract of commands.json of the engine: registered commands and invalid invocations."""

import pytest

from tests.engine.conftest import echo


def test_unknown_command_is_invalid_invocation(project):
    assert project.ah("workflow", "log").refused(2)


@pytest.mark.parametrize("args, missing", [("--reason 1", "<stage>"), ("1", "--reason")])
def test_missing_required_argument_is_invalid_invocation(project, args, missing):
    result = project.ah("workflow", "skip", *args.split())
    assert result.refused(2)
    assert f"{missing.partition(' ')[0]} is required" in result.err


@pytest.mark.parametrize("args", [("--no-such", "x"), ("--mode", "slow")])
def test_run_refuses_an_input_the_workflow_does_not_take(project, args):
    project.workflow("t-modes", {"main": [{"id": "a", "uses": "shell", "with": {"run": "true"}}]},
                     inputs={"mode": {"type": "string", "default": "fast", "enum": ["fast", "full"]}})
    result = project.ah("workflow", "run", "t-modes", *args)
    assert result.refused(2)
    assert args[0] in result.err


def short(project):
    """Workflow t-short with short names of its own and of its inputs."""
    project.workflow("t-short", {"main": echo("a")}, alias="ts", inputs={
        "count": {"type": "integer", "default": 1, "alias": "n"}, "strict": {"type": "boolean", "default": False, "alias": "s"},
        "word": {"type": "string", "default": "", "alias": "w"}})


def test_run_takes_short_names(project):
    short(project)
    result = project.ah("workflow", "run", "ts", "-s", "-n", "2", "-w=-n")
    assert result.code == 0, result.err
    [started] = project.data("engine/run.started")
    assert (started["workflow"], started["inputs"]) == ("t-short", {"count": 2, "strict": True, "word": "-n"})


@pytest.mark.parametrize("args, named", [(("-x", "1"), "-x"), (("-n", "2", "--count", "3"), "--count")])
def test_run_refuses_a_short_name_it_does_not_know_or_that_repeats_a_flag(project, args, named):
    short(project)
    result = project.ah("workflow", "run", "t-short", *args)
    assert result.refused(2)
    assert named in result.err


# Код 0 - проверки входов пройдены, запуск дошел до конца.
def answers(result, code):
    """The run went to its end, or was refused with the code."""
    return result.code == 0 if code == 0 else result.refused(code)


TAKES = {"word": ("string", "required"), "count": ("int", "optional"), "items": ("list[string]", "optional"), "note": ("string", "optional")}


@pytest.mark.parametrize("args, code, named", [
    ((), 2, "--word"), (("--word", "7", "--count", "7"), 0, ""),
    (("--word", "a", "--count", "two"), 2, "--count"), (("--word", "a", "--items", '["b"]'), 0, ""),
])
def test_run_of_one_place_takes_the_data_it_reads_as_flags(project, args, code, named):
    project.workflow("t-reads", {
        "gives": {"writes": {name: "${{ .run.id }}" for name in TAKES}, "steps": echo("gives")},
        "needs": {"reads": {name: need for name, (_, need) in TAKES.items()}, "steps": echo("${{ .data.word }}")},
    }, data={name: {"type": type_} for name, (type_, _) in TAKES.items()})
    result = project.ah("workflow", "run", "t-reads", "--stage", "needs", *args)
    assert answers(result, code)
    assert named in result.err


@pytest.mark.parametrize("args, code, named", [
    (("--kind", "back"), 2, "--version"), (("--kind", "back", "--version", "1-rc"), 0, ""),
    (("--issue", ""), 2, "--issue or --text"),
])
def test_input_expects_values_of_other_inputs_before_the_first_step(project, args, code, named):
    project.workflow("t-expects", {"main": echo("a")}, inputs={
        "issue": {"type": "string", "default": "1", "expects": {"": {"text": ".+"}}}, "text": {"type": "string", "default": ""},
        "version": {"type": "string", "default": ""}, "kind": {
        "type": "string", "default": "new", "enum": ["new", "back"], "expects": {"new": {"version": "^[0-9]*$"}, "back": {"version": ".+"}}}})
    result = project.ah("workflow", "run", "t-expects", *args)
    assert answers(result, code)
    assert named in result.err
