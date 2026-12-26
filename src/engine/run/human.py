"""Commands of a human inside a run, given in the terminal or by a message."""

from collections.abc import Callable
from typing import NamedTuple

from core.lib.refusal import INVALID, Refusal

from ..api.types import CommandSource
from ..journal import machine
from ..messages import msg
from . import answer
from .answer import Answer
from .live import Live
from .service import Service, decide, reply, resume, skip

_MOVES: dict[str, machine.Command] = {"resume": "resume", "skip": "skip", "cancel": "cancel"}


class Order(NamedTuple):
    """Command of a human."""

    name: str                      # имя команды без ah workflow
    source: CommandSource
    run: str | None = None         # None - запуск ветки
    place: str = ""                # место или <место>.<шаг>, которые пропустить
    number: int = 0                # номер требования
    text: str | None = None        # причина или правки человека


_ACTIONS: dict[str, Callable[[Live, Order], None]] = {
    "resume": lambda live, order: resume(live, order.source),
    "skip": lambda live, order: skip(live, order.place, order.text or "", order.source),
    "accept": lambda live, order: reply(live, order.text, order.source),
    "requirement defer": lambda live, order: decide(live, order.number, "deferred", order.text or ""),
    "requirement drop": lambda live, order: decide(live, order.number, "dropped", order.text or ""),
}


def number(text: str, least: int) -> int:
    """Returns a text as a number not below the least one."""
    if not (text.isascii() and text.isdigit() and int(text) >= least):
        raise Refusal(INVALID, msg("number_wrong", text, least))
    return int(text)


def is_command(text: str) -> bool:
    """Tells whether a message is a command, not an answer."""
    return text.split()[:2] == ["ah", "workflow"]


# named узнает id запуска до его шагов; wait - сколько секунд ждать блокировку, None - предел из конфига; brief - шагов не ждать.
def obey(service: Service, order: Order, named: Callable[[str], None], *, wait: float | None = None, brief: bool = False) -> Answer:
    """Executes a command of a human."""
    target = service.find(order.run)

    def moved() -> None:
        if order.source == "shell":
            machine.call(target, _MOVES[order.name])
        named(target)

    if order.name == "cancel":
        service.cancel(target, order.text, order.source, wait)
        moved()
        return Answer()

    def act(live: Live) -> None:
        _ACTIONS[order.name](live, order)
        if order.name in _MOVES:
            moved()

    return answer.of(service.lead(target, act, wait=wait, brief=brief))
