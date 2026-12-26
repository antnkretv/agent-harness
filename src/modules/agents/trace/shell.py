"""Shell commands of a step."""

from collections.abc import Iterable, Iterator

from engine.api import Event, journal
from engine.api.types import ToolCall


def recorded(events: Iterable[Event]) -> Iterator[tuple[str, int | None]]:
    """Returns the commands hooks have written down with their exit codes, None for an unknown one."""
    for event in events:
        if event["type"] == "agents/agent.command.finished":
            command = event["data"]["command"]
            # Длинную строку журнал хранит ссылкой.
            yield command if isinstance(command, str) else journal.text(command), event["data"].get("exitCode")


def called(calls: Iterable[ToolCall]) -> Iterator[tuple[str, int | None]]:
    """Returns the commands of a transcript with their exit codes, None for an unknown one."""
    for call in calls:
        command = call["input"].get("command")
        if isinstance(command, str):
            yield command, call.get("exitCode")
