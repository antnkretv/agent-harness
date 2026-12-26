"""What a finished run tells the human."""

from collections.abc import Mapping, Sequence
from typing import Any

from core.context import texts
from core.registry import calls

from ..api.types import Event, TranscriptIn, Usage
from ..context.step import task_text
from .live import Live


# Слоты - outputs workflow и то, что о запуске знает сам движок. Строка, у слота которой нет значения, не печатается.
def told(live: Live) -> str:
    """Returns the template summary of the workflow with its slots filled, empty without the template."""
    run = live.run
    template = texts.joined(texts.find(live.config, "template", f"{run.workflow}/summary"))
    if not template or run.stage is not None:
        return ""
    events = [record.event for record in live.journal.whole(run.id)]
    output = next(event["data"].get("output", {}) for event in reversed(events) if event["type"] == "engine/run.finished")
    title = (task_text(live) or "").strip().partition("\n")[0]
    slots = {**output, **_spent(live, events), "task": " ".join([*map(str, run.task.values()), title]).strip(),
             **{status: "; ".join(f"{item['id']}. {item['text']}" for item in run.requirements if item["status"] == status)
                for status in ("deferred", "dropped")}}
    known = {name: value for name, value in slots.items() if value not in (None, "")}
    without = dict.fromkeys(known, "")
    lines = [line for line in template.splitlines() if "${" not in texts.substitute(line, without)]
    return texts.substitute("\n".join(lines), known).strip()


# Расход шага headless пишет событие, расход сессии знает только ее агент. Без одной из сессий сумма неверна, и ее нет.
def _spent(live: Live, events: Sequence[Event]) -> dict[str, str]:
    """Returns the usage of the sessions of a run by the names of its fields."""
    found = [_of_session(live, session) for session in live.run.sessions] if live.run.attended else \
        [event["data"] for event in events if event["type"].endswith("/usage")]
    known = [usage for usage in found if usage]
    if not known or len(known) < len(found):
        return {}
    totals = {name: sum(usage[name] for usage in known) for name in Usage.__annotations__ if all(name in usage for usage in known)}
    return {name: f"{value:.2f}" if name == "cost" else str(value) for name, value in totals.items()}


def _of_session(live: Live, session: str) -> Mapping[str, Any] | None:
    """Returns the usage of a session, nothing when no agent tells it."""
    asked: TranscriptIn = {"session": session}
    answers = calls.call_each(live.config, "transcript", asked).values()
    return next((answer["data"]["usage"] for answer in answers if answer["status"] == "success" and "usage" in answer["data"]), None)
