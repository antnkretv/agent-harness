"""Blocks a run whose agent repeats what a rule denies."""

from ..api.types import HookIn, HookOut, RunView
from ..messages import msg
from ..run.accept import blocked
from ..run.here import live


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    here = live()
    denied, count = here.run.denied
    if run and denied and not here.run.blocked and count >= here.scope.engine_limit("sameDenial"):
        here.emit(blocked(run["run"], "sameDenial", msg("same_denial", count, denied["reason"]), run["stage"] or None, run["step"] or None))
    return None
