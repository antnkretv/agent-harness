"""Keeps the machine file with secrets away from the tools that read files."""

from engine.api.types import HookIn, HookOut, RunView
from modules.agents.secrets import machine_file


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.before":
        return None
    given = event["input"]
    return machine_file.denied(given.get("file_path") or given.get("path"), search=event["tool"] == "Grep")
