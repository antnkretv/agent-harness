"""Leaves edits of a parallel step to its subagents."""

from engine.api import context
from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg
from ..trace.paths import project_file
from ..trace.step import parallel, visit


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "tool.before" or event["tool"] != "edit" or "subagent" in event or run is None or "attempt" not in run:
        return None
    work = parallel(visit(run["step"]))
    if work is None or not work.delegated or not project_file(context.current()["workdir"], event["input"].get("path", "")):
        return None
    return {"decision": "deny", "reason": msg("coordinator_denied", work.shown)}
