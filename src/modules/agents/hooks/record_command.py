"""Writes down shell commands of a step for its acceptance."""

from engine.api import journal
from engine.api.types import HookIn, HookOut, RunView

from ..types import CommandFinished


# Код выхода и вывод есть только у команды оболочки. Без кода она успехом не считается, но прежний ее успех уже не последний.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.after" or run is None or "attempt" not in run or not {"exitCode", "output"} & event.keys():
        return None
    data: CommandFinished = {"command": event["input"]["command"]}
    if "exitCode" in event:
        data["exitCode"] = event["exitCode"]
    if "subagent" in event:
        data["subagent"] = event["subagent"]
    journal.emit("agents/agent.command.finished", data)
    return None
