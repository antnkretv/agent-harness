"""Blocks a run whose agent repeats what a rule denies."""

from ..api.types import HookIn, HookOut, RunView
from ..messages import msg
from ..run.accept import blocked
from ..run.here import alone, live
from ..run.live import Live


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if _reason(live()) is None:
        return None
    with alone() as here:
        reason = _reason(here) if here else None
        if here and reason:
            here.emit(blocked(here.run.id, "sameDenial", reason, *here.run.at))
    return None


def _reason(here: Live) -> str | None:
    """Returns why the run has to stop."""
    denied, count = here.run.denied
    if denied is None or here.run.blocked or count < here.scope.engine_limit("sameDenial"):
        return None
    return msg("same_denial", count, denied["reason"])
