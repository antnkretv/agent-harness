"""Cross-checks of command declarations that core.schema.json cannot express."""

import json

import pytest

from tests.conftest import SRC, commands

COMMANDS = commands("core")
EXIT_CODES = json.loads((SRC / "core" / "commands.json").read_text(encoding="utf-8"))["exitCodes"]


@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_command_usage_and_exit_codes(name):
    command = COMMANDS[name]
    assert command["usage"].startswith(f"ah {name}")
    assert set(map(str, command["exit"])) <= set(EXIT_CODES)
