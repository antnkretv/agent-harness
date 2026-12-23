"""Cross-checks of commands, events and hook rules of the engine that its schemas cannot express."""

import json
import re
import typing

import pytest

from engine.api import types as api_types
from engine.definition.expressions import FUNCTIONS
from tests.conftest import SRC, commands

COMMANDS = commands("engine")
EXIT_CODES = json.loads((SRC / "core" / "commands.json").read_text(encoding="utf-8"))["exitCodes"]
EVENTS, HOOKS = (json.loads((SRC / "engine" / name).read_text(encoding="utf-8")) for name in ("events.json", "hooks.json"))


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_event_data_type_exists(name):
    assert hasattr(api_types, EVENTS[name]["data"]), EVENTS[name]["data"]


def test_functions_an_expression_may_call_are_in_the_reference():
    text = (SRC.parent / "docs" / "engine" / "README.md").read_text(encoding="utf-8")
    assert tuple(re.findall(r"^\| `(\w+)\(", text, re.MULTILINE)) == FUNCTIONS


@pytest.mark.parametrize("name", sorted(HOOKS))
def test_hook_event_is_common_event(name):
    assert HOOKS[name]["event"] in typing.get_args(api_types.HookEvent)


def test_starter_of_a_run_has_a_part_of_the_commands_of_a_human():
    human, starter = ({name for name, command in COMMANDS.items() if command.get(who)} for who in ("human", "starter"))
    assert starter == {"workflow resume", "workflow skip", "workflow cancel"} == set(
        f"workflow {name}" for name in typing.get_args(typing.get_type_hints(api_types.SessionCalled)["command"]) if name != "run")
    assert human - starter == {
        "workflow accept", "workflow requirement defer", "workflow requirement drop", "workflow log prune"}


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_command_usage_and_exit_codes(name):
    command = COMMANDS[name]
    assert command["usage"].startswith(f"ah {name}")
    assert set(map(str, command["exit"])) <= set(EXIT_CODES)
