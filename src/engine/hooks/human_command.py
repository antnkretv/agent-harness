"""Executes a command of a run that a human sends as a message."""

import shlex

from core.api.cli import Command, parse
from core.config import current
from core.lib.refusal import INVALID, Refusal
from core.registry.declarations import running

from ..api.types import HookIn, HookOut, RunView
from ..journal.machine import CORRELATION
from ..journal.prune import cleaned
from ..messages import msg
from ..run.answer import warn
from ..run.human import Order, is_command, number, obey
from ..run.service import Service


# Ждать блокировку и шаги хук не может: агент ограничивает его время.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "prompt.submit" or not event["human"] or event.get("asked") or not is_command(event["prompt"]):
        return None
    try:
        lines = _executed(event["prompt"], run["run"] if run else None)
    except Refusal as refusal:
        return {"decision": "deny", "reason": str(refusal)}
    return {"decision": "context", "context": msg("command_done", "\n".join(lines).strip())} if lines is not None else None


def _executed(text: str, run: str | None) -> list[str] | None:
    """Executes a message if it is a command of a human and returns the lines the command would print."""
    said = text.split()
    commands = running().parts["engine"].data["commands"]
    for name, declaration in commands.items():
        size = len(name.split())
        if declaration.get("human") and said[1:size + 1] == name.split():
            break
    else:
        return None
    try:
        words = shlex.split(text)
    except ValueError as error:
        raise Refusal(INVALID, f"{text}: {error}") from None
    given = parse(Command(declaration["usage"], tuple(words[size + 1:])))
    if name == "workflow log prune":
        return cleaned(current.project(), number(given.get("skip", "0"), 0), warn)
    lines: list[str] = []
    order = Order(name.removeprefix("workflow "), "message", given.get("id") or run, given.get("stage", ""),
                  number(given["number"], 1) if "number" in given else 0, given.get("reason", given.get("changes")))
    told = obey(Service(current.valid(), warn), order, lambda target: lines.append(f"{CORRELATION}{target}"), wait=0, brief=True)
    return [*lines, *([told.text] if told.text is not None else [])]
