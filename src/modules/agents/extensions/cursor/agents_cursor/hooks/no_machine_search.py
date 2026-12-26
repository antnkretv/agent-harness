"""Keeps the machine file with secrets out of what a search shows."""

from engine.api.types import HookIn, HookOut, RunView
from modules.agents.secrets import machine_file


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.before" or event["tool"] != "Grep":
        return None
    return machine_file.denied(event["input"].get("file_path"), search=True)
