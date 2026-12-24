"""Commands of a run that a human gives from a terminal or by a message."""

from collections.abc import Callable, Mapping
from typing import Any

from core.lib.refusal import INVALID, Refusal

from ..api.types import CommandSource
from ..journal import machine
from ..messages import msg
from . import answer
from .live import Live
from .service import Service, decide, reply, resume, skip


_MOVES: dict[str, machine.Command] = {"resume": "resume", "skip": "skip", "cancel": "cancel"}
_ACTIONS: dict[str, Callable[[Live, Mapping[str, Any], CommandSource], None]] = {
    "resume": lambda live, given, source: resume(live, source),
    "skip": lambda live, given, source: skip(live, given["stage"], given["reason"], source),
    "accept": lambda live, given, source: reply(live, given.get("changes"), source),
    "requirement defer": lambda live, given, source: decide(live, number(given["number"], 1), "deferred", given.get("reason", "")),
    "requirement drop": lambda live, given, source: decide(live, number(given["number"], 1), "dropped", given["reason"]),
}


def is_command(text: str) -> bool:
    """Tells whether a message is a command, not an answer."""
    return text.split()[:2] == ["ah", "workflow"]


def number(text: str, least: int) -> int:
    """Returns an argument as a number not below the least one."""
    if not (text.isascii() and text.isdigit() and int(text) >= least):
        raise Refusal(INVALID, msg("number_wrong", text, least))
    return int(text)


# run - запуск сессии, которая прислала сообщение; wait - сколько секунд ждать блокировку, None - предел из конфига.
def obey(service: Service, name: str, given: Mapping[str, Any], source: CommandSource, *, run: str | None = None,
         wait: float | None = None) -> int:
    """Executes a command of a human, prints its answer and returns the exit code."""
    target = service.find(given.get("id") or run)

    def named() -> None:
        if source == "shell":
            machine.call(target, _MOVES[name])
        answer.name(target)

    if name == "cancel":
        service.cancel(target, given.get("reason"), source, wait)
        named()
        return 0

    def told(live: Live) -> None:
        _ACTIONS[name](live, given, source)
        if name in _MOVES:
            named()

    return answer.told(service.lead(target, told, wait=wait))
