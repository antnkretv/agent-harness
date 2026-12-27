"""Keeps the machine file with secrets away from the agent."""

from engine.api.types import HookIn, HookOut, RunView
from modules.agents.secrets import machine_file


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    return machine_file.denied(event["path"]) if event["event"] == "file.read" else None
