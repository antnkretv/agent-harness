"""Keeps edits of the project in the working copy of the task."""

from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg
from .place import edited, working_copy


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if run is None or edited(event, run) != "project":
        return None
    return {"decision": "deny", "reason": msg("edit_outside", working_copy(run))}
