"""CLI contract of commands.json of the engine: registered commands and invalid invocations."""

import re

import pytest

from tests.conftest import commands
from tests.engine.conftest import echo

COMMANDS = commands("engine")
# Arguments of usage outside brackets.
REQUIRED = {command: re.findall(r"--[a-z-]+ <[^>]+>|<[^>]+>", re.sub(r"\[[^]]*\]", "", data["usage"]))
            for command, data in sorted(COMMANDS.items())}


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_unknown_option_is_invalid_invocation(project, command):
    assert project.ah(*command.split(), "--no-such-option").refused(2)


# Commands of workflow runs have no names without the prefix.
@pytest.mark.parametrize("command", ["next", "workflow", "workflow no-such-command", "workflow log"])
def test_unknown_command_is_invalid_invocation(project, command):
    assert project.ah(*command.split()).refused(2)


@pytest.mark.parametrize("command, missing", [(command, form) for command, forms in REQUIRED.items() for form in forms])
def test_missing_required_argument_is_invalid_invocation(project, command, missing):
    given = " ".join(form for form in REQUIRED[command] if form != missing)
    result = project.ah(*command.split(), *re.sub("<[^>]+>", "1", given).split())
    assert result.refused(2)
    assert f"{missing.partition(' ')[0]} is required" in result.err


@pytest.mark.parametrize("args", [("--no-such", "x"), ("--mode", "slow"), ("--issue", "7")])
def test_run_refuses_an_input_the_workflow_does_not_take(project, args):
    project.workflow("t-modes", {"main": [{"id": "a", "uses": "shell", "with": {"run": "true"}}]},
                     inputs={"mode": {"type": "string", "default": "fast", "enum": ["fast", "full"]}})
    result = project.ah("workflow", "run", "t-modes", *args)
    assert result.refused(2)
    assert args[0] in result.err


def one_place(project):
    """Workflow whose place takes a number and words from another place, plain and inside a condition."""
    words = {"word": {"type": "string"}, "count": {"type": "integer"}, "tail": {"type": "string"}}
    project.workflow("t-one", {
        "gives": {"writes": {"given": "${{ .run.id }}"}, "steps": echo("gives")},
        "needs": {"inputs": words, "steps": echo("${{ .inputs.word }}")},
    }, [{"id": "gives", "optional": True}, {"id": "needs", "with": {
        "word": "${{ .inputs.mode == \"fast\" ? .inputs.mode : .data.given }}", "count": 1, "tail": "${{ .inputs.mode }}"}}],
        inputs={"mode": {"type": "string", "default": "fast", "enum": ["fast", "ci"], "needs": {"ci": "cicd"}}},
        data={"given": {"type": "string"}})


# Код 0 - проверки входов пройдены, запуск дошел до конца.
def answers(result, code):
    """The run went to its end, or was refused with the code."""
    return result.code == 0 if code == 0 else result.refused(code)


@pytest.mark.parametrize("args, code, named", [
    ((), 2, "--word"),
    (("--word", "a"), 0, ""),
    (("--word", "a", "--count", "2"), 0, ""),
    (("--word", "a", "--count", "two"), 2, "--count"),
])
def test_run_of_one_place_needs_what_other_places_give(project, args, code, named):
    one_place(project)
    result = project.ah("workflow", "run", "t-one", "--stage", "needs", *args)
    assert answers(result, code)
    assert named in result.err


def test_flag_of_one_place_counts_in_the_check_of_modules(project):
    one_place(project)
    result = project.ah("workflow", "run", "t-one", "--stage", "needs", "--word", "a", "--tail", "ci")
    assert result.refused(2)
    assert "cicd" in result.err


TAKES = {"word": ("string", "required"), "count": ("int", "optional"), "items": ("list[string]", "optional"), "note": ("string", "optional")}


@pytest.mark.parametrize("args, code, named", [
    ((), 2, "--word"), (("--word", ""), 2, "--word"), (("--word", "a"), 0, ""), (("--word", "7", "--count", "7"), 0, ""),
    (("--word", "a", "--count", "two"), 2, "--count"), (("--word", "a", "--items", '["b"]'), 0, ""),
    (("--word", "a", "--items", "b"), 2, "--items"), (("--word", "a", "--items", "[1]"), 2, "--items"),
    (("--word", "a", "--unread", "b"), 2, "--unread"), (("--word", "a", "--mode", "short"), 2, "--word"),
    (("--word", "abcd", "--mode", "short"), 2, "--word"), (("--word", "ab", "--mode", "short"), 0, ""),
])
def test_run_of_one_place_takes_the_data_it_reads_as_flags(project, args, code, named):
    project.workflow("t-reads", {
        "gives": {"writes": {name: "${{ .run.id }}" for name in TAKES}, "steps": echo("gives")},
        "needs": {"inputs": {"mode": {"type": "string", "default": "any", "expects": {"short": {"word": "^..$"}}}},
                  "reads": {name: need for name, (_, need) in TAKES.items()}, "steps": echo("${{ .data.word }}")},
    }, data={**{name: {"type": type_} for name, (type_, _) in TAKES.items()}, "unread": {"type": "string"}})
    result = project.ah("workflow", "run", "t-reads", "--stage", "needs", *args)
    assert answers(result, code)
    assert named in result.err


def test_run_of_one_place_starts_with_the_data_of_the_workflow_inputs(project):
    project.workflow("t-seed", {"gives": {"writes": {"word": "${{ .run.id }}"}, "steps": echo("gives")},
                                "needs": {"reads": {"word": "required"}, "steps": echo("${{ .data.word }}")}},
                     inputs={"word": {"type": "string", "default": "", "needs": {"ci": "cicd"}}},
                     data={"word": {"type": "string", "input": "word"}}, commit=False)
    run = ("workflow", "run", "t-seed", "--stage", "needs")
    assert "--word" in project.ah(*run).err
    result = project.ah(*run, "--word", "ci")
    assert result.refused(2) and "cicd" in result.err
    project.config({"workflows": {"t-seed": {"inputs": {"word": "preset"}}}})
    assert project.ah(*run).code == 0


@pytest.mark.parametrize("args, named", [
    (("--stage", ""), "--stage"), (("--stage=",), "--stage"), (("--skip", ""), "--skip"), (("--skip", "gives,"), "--skip"),
])
def test_empty_name_of_a_place_is_refused(project, args, named):
    one_place(project)
    result = project.ah("workflow", "run", "t-one", *args)
    assert result.refused(2)
    assert f"{named}: a name is empty" in result.err


def test_place_whose_stage_has_no_files_is_named(project):
    project.workflow("t-lost", {"main": echo("a")}, [{"id": "main"}, {"id": "last", "stage": "lost"}])
    result = project.ah("workflow", "run", "t-lost", "--stage", "last")
    assert result.refused(2)
    assert "lost" in result.err and "no place" not in result.err


@pytest.mark.parametrize("args, code", [
    (("--count", "7", "--fast", "true"), 0), (("--count", "7a"), 2), (("--count", ""), 2), (("--fast", "yes"), 2)])
def test_flag_becomes_a_value_of_the_input_type(project, args, code):
    project.workflow("t-typed", {"main": echo("a")}, inputs={
        "count": {"type": "integer", "default": 0}, "fast": {"type": "boolean", "default": False}})
    assert answers(project.ah("workflow", "run", "t-typed", *args), code)


@pytest.mark.parametrize("args, code, named", [
    ((), 0, ""), (("--kind", "back"), 2, "--version"), (("--kind", "back", "--version", "1-rc"), 0, ""),
    (("--version", "1-rc"), 2, "--version"),
])
def test_input_expects_values_of_other_inputs_before_the_first_step(project, args, code, named):
    project.workflow("t-expects", {"main": echo("a")}, inputs={"version": {"type": "string", "default": ""}, "kind": {
        "type": "string", "default": "new", "enum": ["new", "back"], "expects": {"new": {"version": "^[0-9]*$"}, "back": {"version": ".+"}}}})
    result = project.ah("workflow", "run", "t-expects", *args)
    assert answers(result, code)
    assert named in result.err
