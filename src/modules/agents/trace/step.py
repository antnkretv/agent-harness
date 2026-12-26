"""Traces of a step in the journal: its events, its parallel work and its subagents."""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from engine.api import Event, journal


# delegated - файлы правят субагенты, а не сессия; limit - сколько субагентов может работать сразу.
@dataclass(frozen=True)
class Parallel:
    """Parallel work of a step."""

    delegated: bool
    limit: float
    shown: str
    events: list[Event]   # следы с тех пор, как действует это значение


@dataclass
class Span:
    """Work of a subagent."""

    start: datetime
    end: datetime | None = None
    denied: bool = False

    # Агент, который запрет исполнил, конца не пришлет.
    @property
    def worked(self) -> bool:
        return not self.denied or self.end is not None


# Прошлый заход на место судили по его следам. Смена сессии к шагу не относится, но обрывает его субагентов.
def visit(step: str) -> list[Event]:
    """Returns events of a step since the run has come to its place."""
    found: list[Event] = []
    for event in journal.read():
        if event["type"] == "engine/stage.started":
            found = []
        elif event.get("step") == step or _breaks_off(event):
            found.append(event)
    return found


# Какие шаги ведут субагенты, говорит сам шаг: у остальных параметра нет. Человек меняет значение посреди шага, и прежнюю работу
# по новому не судят.
def parallel(events: Iterable[Event]) -> Parallel | None:
    """Returns the parallel work of a step, nothing for a step without the parameter."""
    value, mode = None, None
    since: list[Event] = []
    for event in events:
        if event["type"] == "engine/step.started":
            given = event["data"].get("input", {}).get("parallel")
            if given != value:
                value, since = given, []
        elif event["type"] == "engine/agent.task.assigned":
            mode = event["data"]["mode"]
        since.append(event)
    if value is None:
        return None
    asked = math.inf if value == "max" else int(value)
    # Роль в режиме субагента исполняет субагент и без параллельной работы.
    return Parallel(asked > 0, max(asked, 1) if mode == "subagent" else asked, str(value), since)


# Старты движок разбирает по одному, поэтому отказ относится к следующему за ним старту.
def spans(events: Iterable[Event]) -> list[Span]:
    """Returns the work of subagents the hooks have told about."""
    found: list[Span] = []
    working: dict[str, Span] = {}
    denied = False
    for event in events:
        data: Mapping[str, Any] = event["data"]
        name = data.get("subagent")
        if event["type"] == "engine/hook.denied" and data["event"] == "subagent.start":
            denied = True
        elif event["type"] == "engine/agent.subagent.started":
            working[data["subagent"]] = Span(at(event["time"]), denied=denied)
            found.append(working[data["subagent"]])
            denied = False
        elif event["type"] == "engine/agent.subagent.finished" and name in working:
            working.pop(name).end = at(event["time"])
        elif _breaks_off(event):
            for span in working.values():
                if not span.denied:
                    span.end = span.end or at(event["time"])
        elif name in working and working[name].end:   # пережил предполагаемый обрыв
            working[name].end = at(event["time"])
    return found


# Начала и конца агент не прислал: субагент работал от первого своего вызова до последнего.
def active(events: Iterable[Event]) -> list[Span]:
    """Returns the work of subagents their calls tell about."""
    found: dict[str, Span] = {}
    for event in events:
        if name := event["data"].get("subagent"):
            span = found.setdefault(name, Span(at(event["time"])))
            span.end = at(event["time"])
    return list(found.values())


def at(time: str) -> datetime:
    """Returns a moment of an event or of a call."""
    return datetime.fromisoformat(time)


# О конце субагентов оборванной сессии агент не скажет. Та же сессия после обрыва продолжает запуск командой run, но ее зовет и
# живая, поэтому обрыв - предположение: субагент, который дал о себе знать позже, все это время работал.
def _breaks_off(event: Event) -> bool:
    """Tells whether subagents at work before an event may be gone after it."""
    return event["type"] == "engine/session.bound" or (event["type"] == "engine/run.resumed" and event["data"]["by"] == "run")
