"""Command lines of the CLI of agents."""

import sys
from pathlib import Path

from modules.agents.launch import shell


# cmd.exe одинарных кавычек не знает, а & вне двойных начинает новую команду.
def test_line_for_windows_keeps_every_argument_whole(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    line = shell.line(["claude", "--mcp-config", '{"mcpServers": {}}', "--cd", r"C:\R&D"], Path("prompt.md"))
    assert line == r'"claude" "--mcp-config" "{\"mcpServers\": {}}" "--cd" "C:\R&D" < "prompt.md"'
