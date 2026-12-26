"""Records the start of a subagent of the task."""

from ..api.types import HookIn, HookOut, RunView
from ..journal.log import Draft
from ..run.here import live


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if run and "attempt" in run and event["event"] == "subagent.start":
        data = {"attempt": run["attempt"], "subagent": event["subagent"]}
        live().emit(Draft("engine/agent.subagent.started", data, run["stage"], run["step"]))
    return None
