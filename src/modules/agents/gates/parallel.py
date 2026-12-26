"""Gate agents/parallel: subagents have done the work of a parallel step within their limit, and nobody else has."""

from collections.abc import Iterator, Sequence
from datetime import datetime, timezone

from core.api import Finding, GateResult, config
from engine.api import Event
from engine.api import context as run_context
from engine.api.types import StepGateInput, TranscriptOut

from ..messages import msg
from ..trace import transcript
from ..trace.paths import project_file
from ..trace.step import Span, active, at, parallel, spans, visit
from .result import finding, result

_NEVER = datetime.max.replace(tzinfo=timezone.utc)


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _findings(input))


def _findings(input: StepGateInput) -> Iterator[Finding]:
    if "step" not in input:   # ah gate зовет гейт вне шага
        return
    name, work = input["gate"], parallel(visit(input["step"]))
    if work is None or not _capable(work.events):
        return
    source = input.get("source")
    told = transcript.told(work.events) if work.delegated or source == "transcript" else None
    if source == "transcript":
        if told is None:   # сверить нечем
            return
        workers = [Span(at(span["start"]), at(span["end"]) if "end" in span else _last(told, span["id"])) for span in told["subagents"]]
    else:
        workers = [span for span in (active(work.events) if source == "tool.after" else spans(work.events)) if span.worked]
    if work.delegated:
        if not workers:
            yield finding(name, msg("parallel_unused", work.shown))
        yield from (finding(name, msg("coordinator_edits", path, work.shown), path) for path in _edited(told))
    together = _together(workers)
    if together > work.limit:
        yield finding(name, msg("subagents_over", together, work.shown))


# Кто ведет шаг, говорят его события; без них - любой из подключенных.
def _capable(events: Sequence[Event]) -> bool:
    """Tells whether the agent of a step tells calls of its subagents apart."""
    agents = config.extensions("agents")
    leading = {event["agent"] for event in events if "agent" in event} & agents.keys()
    return all(agents[name]["capabilities"]["parallel"] for name in leading or agents)


# Сессию оборвали: дольше последнего своего вызова субагент не работал.
def _last(told: TranscriptOut, subagent: str) -> datetime | None:
    """Returns when a subagent has called a tool for the last time."""
    return max((at(call["time"]) for call in told["calls"] if call.get("subagent") == subagent), default=None)


def _edited(told: TranscriptOut | None) -> list[str]:
    """Returns files of the project the main session has edited."""
    workdir = run_context.current()["workdir"]
    edits = [call["input"].get("path", "") for call in (told["calls"] if told else []) if call["tool"] == "edit" and "subagent" not in call]
    return sorted({path for edit in edits if (path := project_file(workdir, edit))})


def _together(spans: Sequence[Span]) -> int:
    """Returns the largest number of subagents at work at once."""
    return max((sum(other.start <= span.start < (other.end or _NEVER) for other in spans) for span in spans), default=0)
