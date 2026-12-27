"""Keeps the machine file with secrets away from the agent."""

from pathlib import Path

from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "file.read":
        return None
    machine = Path.home() / ".config" / "agent-harness" / "config.yaml"
    if Path(event["path"]).expanduser().resolve() != machine.resolve():
        return None
    return {"decision": "deny", "reason": msg("cursor_machine_file", event["path"])}
