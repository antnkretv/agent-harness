"""What the agents tell about the sessions of a run."""

from collections.abc import Iterator, Sequence
from datetime import datetime

from core.api import call_each
from core.api.types import ApiError
from engine.api import Event, journal
from engine.api.types import TranscriptIn, TranscriptOut

from .step import at


# Чья сессия, знает сам агент: чужую он не найдет. Без одной из сессий ответ неполон, и судить по нему нельзя.
def told(events: Sequence[Event]) -> TranscriptOut | None:
    """Returns the calls in order of time and the subagents of the run since the first of the events, nothing when no agent can tell them."""
    since = at(events[0]["time"])
    known: list[TranscriptOut] = []
    for session in dict.fromkeys(_leading(since)) or [""]:   # хук сессию не назвал - агент знает свою сам
        asked: TranscriptIn = {"session": session}
        answers = call_each("transcript", asked).values()
        found = [answer["data"] for answer in answers if answer["status"] == "success"]
        cause = next((answer["cause"] for answer in answers if answer["status"] == "error"), None)
        if not found:
            if cause:
                raise ApiError(cause)
            return None
        known += found
    if not known:
        return None
    # Агент отдает вызовы субагентов после вызовов самой сессии, а гейту нужен последний по времени.
    calls = sorted((call for transcript in known for call in transcript["calls"]), key=lambda call: at(call["time"]))
    return {"calls": [call for call in calls if at(call["time"]) >= since],
            "subagents": [span for transcript in known for span in transcript["subagents"] if at(span["start"]) >= since]}


def _leading(since: datetime) -> Iterator[str]:
    """Returns the sessions that have led the run since a moment."""
    bound = list(journal.read(types=["engine/session.bound"]))
    for event, following in zip(bound, [*bound[1:], None]):
        if following is None or at(following["time"]) >= since:
            yield event["data"]["session"]
