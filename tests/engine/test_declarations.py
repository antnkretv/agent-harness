"""Cross-checks of events and hook rules of the engine against its types."""

import json
import typing

import pytest

from engine.api import types as api_types
from tests.conftest import SRC

EVENTS, HOOKS = (json.loads((SRC / "engine" / name).read_text(encoding="utf-8")) for name in ("events.json", "hooks.json"))


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_event_data_type_exists(name):
    assert hasattr(api_types, EVENTS[name]["data"]), EVENTS[name]["data"]


@pytest.mark.parametrize("name", sorted(HOOKS))
def test_hook_event_is_common_event(name):
    assert HOOKS[name]["event"] in typing.get_args(api_types.HookEvent)
