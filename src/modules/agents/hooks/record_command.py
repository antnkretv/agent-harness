"""Writes down shell commands of a step for its acceptance."""

from engine.api import journal
from engine.api.types import HookIn, HookOut, RunView

from ..types import CommandFinished


# Код выхода есть только у команды оболочки.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.after" or run is None or "attempt" not in run or "exitCode" not in event:
        return None
    data: CommandFinished = {"command": event["input"]["command"], "exitCode": event["exitCode"]}
    if "subagent" in event:
        data["subagent"] = event["subagent"]
    journal.emit("agents/agent.command.finished", data)
    return None
