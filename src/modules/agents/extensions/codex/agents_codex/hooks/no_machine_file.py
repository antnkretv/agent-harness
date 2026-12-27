"""Keeps the machine file with secrets away from the tools that take a file."""

from pathlib import Path

from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg


# Файлы Codex читает командами оболочки, а их текст правила не разбирают (ADR 0018).
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.before" or not isinstance(path := event["input"].get("path"), str):
        return None
    machine = Path.home() / ".config" / "agent-harness" / "config.yaml"
    if Path(path).expanduser().resolve() != machine.resolve():
        return None
    return {"decision": "deny", "reason": msg("codex_machine_file", path)}
