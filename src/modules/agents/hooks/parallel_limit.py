"""Keeps the number of subagents at work within the limit of a step."""

from engine.api.types import HookIn, HookOut, RunView

from ..messages import msg
from ..trace.step import parallel, spans, visit


def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "subagent.start" or run is None or "attempt" not in run:
        return None
    work = parallel(visit(run["step"]))
    if work is None or sum(span.end is None and not span.denied for span in spans(work.events)) < work.limit:
        return None
    # С именем отказы одной пачки разные: одинаковые подряд движок счел бы упорством и остановил запуск.
    return {"decision": "deny", "reason": msg("subagent_denied", event["subagent"], work.shown)}
