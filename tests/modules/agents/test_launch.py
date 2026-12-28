"""Command lines of the CLI of agents."""

import sys
from pathlib import Path

from modules.agents.launch import shell


# cmd.exe одинарных кавычек и \" не знает: & вне двойных кавычек начал бы новую команду, а %PATH% раскрылся бы и внутри них.
def test_line_for_windows_keeps_every_argument_whole(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    line = shell.line(["claude", "--mcp-config", '{"a": {}}', "--deny", 'Bash(x "a & b" %PATH%)', "--cd", "C:\\R&D\\"], Path("prompt.md"))
    assert line == ('"claude" "--mcp-config" "{""a"": {}}" "--deny" "Bash(x ""a & b"" %%cd:~,%PATH%%cd:~,%)" '
                    '"--cd" "C:\\R&D\\\\" < "prompt.md"')
