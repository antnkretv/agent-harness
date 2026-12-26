"""Lets a session of a blocked run end."""

from ..api.types import HookIn, HookOut, RunView


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    return {"decision": "allow"} if run and run["state"] == "blocked" else None
