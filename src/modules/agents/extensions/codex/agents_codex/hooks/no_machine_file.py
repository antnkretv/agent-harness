"""Keeps the machine file with secrets away from the tools that take a file."""

from engine.api.types import HookIn, HookOut, RunView
from modules.agents.secrets import machine_file


# Файлы Codex читает командами оболочки, а их текст правила не разбирают (ADR 0018).
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    return machine_file.denied(event["input"].get("path")) if event["event"] == "tool.before" else None
