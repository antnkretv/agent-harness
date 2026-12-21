"""Cross-checks of core declarations that core.schema.json cannot express: commands, events and hooks
against commands.json exit codes and core/api/types.py."""

import json
import typing
from pathlib import Path

import pytest

from core.api import types as api_types

CORE = Path(__file__).resolve().parents[2] / "src" / "core"


def load(name):
    return json.loads((CORE / name).read_text(encoding="utf-8"))


COMMANDS = load("commands.json")
EVENTS = load("events.json")
HOOKS = load("hooks.json")


@pytest.mark.parametrize("name", sorted(COMMANDS["commands"]))
def test_command_usage_and_exit_codes(name):
    command = COMMANDS["commands"][name]
    assert command["usage"].startswith(f"ah {name}")
    assert set(map(str, command["exit"])) <= set(COMMANDS["exitCodes"])


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_event_data_type_exists(name):
    assert hasattr(api_types, EVENTS[name]["data"]), EVENTS[name]["data"]


@pytest.mark.parametrize("name", sorted(HOOKS))
def test_hook_event_is_common_event(name):
    assert HOOKS[name]["event"] in typing.get_args(api_types.HookEvent)
