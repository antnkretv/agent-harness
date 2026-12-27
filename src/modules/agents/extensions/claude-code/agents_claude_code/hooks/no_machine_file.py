"""Keeps the machine file with secrets away from the tools that read files."""

from pathlib import Path

from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg


# Поиск печатает строки файлов каталога, поэтому каталог над файлом закрыт для него тоже.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.before":
        return None
    path = event["input"].get("file_path") or event["input"].get("path") or ("." if event["tool"] == "Grep" else None)
    if not isinstance(path, str):
        return None
    machine, place = (Path.home() / ".config" / "agent-harness" / "config.yaml").resolve(), Path(path).expanduser().resolve()
    if place != machine and not (event["tool"] == "Grep" and machine.is_relative_to(place)):
        return None
    return {"decision": "deny", "reason": msg("claude_machine_file", path)}
