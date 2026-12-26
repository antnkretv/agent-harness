"""Writes down files read on a step for its acceptance."""

from engine.api import journal
from engine.api.types import HookIn, HookOut, RunView

from ..types import FileRead


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "file.read" or run is None or "attempt" not in run:
        return None
    data: FileRead = {"path": event["path"]}
    if "subagent" in event:
        data["subagent"] = event["subagent"]
    journal.emit("agents/agent.file.read", data)
    return None
