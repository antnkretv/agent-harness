"""Keeps the code as it is until the requirements are accepted."""

from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg
from .place import edited

_BEFORE = ("plan", "plan-accept")


# Процедура пишет файлы плана сама.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if run is None or run.get("procedure") or not (run["stage"] in _BEFORE or run["step"] == "requirements") or edited(event, run) != "copy":
        return None
    return {"decision": "deny", "reason": msg("edit_early", f"{run['stage']}.{run['step']}")}
