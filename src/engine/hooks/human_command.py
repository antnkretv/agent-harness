"""Executes a command of a run that a human sends as a message."""

import re
import shlex
import sys
from collections.abc import Mapping, Sequence
from contextlib import redirect_stdout
from io import StringIO
from typing import Any

from core.config import current
from core.lib.refusal import INVALID, Refusal
from core.registry.declarations import running

from ..api.types import HookIn, HookOut, RunView
from ..journal.prune import told
from ..messages import msg
from ..run.human import number, obey
from ..run.service import Service

_PREFIX = ("ah", "workflow")


# Ждать блокировку хук не может: агент ограничивает его время.
def rule(event: HookIn, run: RunView | None) -> HookOut | None:
    if event["event"] != "prompt.submit" or not event["human"] or tuple(event["prompt"].split()[:2]) != _PREFIX:
        return None
    printed = StringIO()
    try:
        with redirect_stdout(printed):
            if not _executed(event["prompt"], run["run"] if run else None):
                return None
    except Refusal as refusal:
        return {"decision": "deny", "reason": str(refusal)}
    return {"decision": "context", "context": msg("command_done", printed.getvalue().strip())}


def _executed(text: str, run: str | None) -> bool:
    """Executes a message if it is a command of a human."""
    try:
        words = shlex.split(text)
    except ValueError as error:
        raise Refusal(INVALID, f"{text}: {error}") from None
    commands = running().parts["engine"].data["commands"]
    for name, declaration in commands.items():
        size = len(name.split())
        if declaration.get("human") and words[1:size + 1] == name.split():
            break
    else:
        return False
    given = _arguments(declaration["usage"], words[size + 1:])
    if name == "workflow log prune":
        told(current.project(), number(given.get("skip", "0"), 0), _warn)
    else:
        obey(Service(current.valid(), _warn), name.removeprefix("workflow "), given, "message", run=run, wait=0)
    return True


# Разбор командной строки ядра службам закрыт, а у команд человека аргументы простые.
def _arguments(usage: str, words: Sequence[str]) -> Mapping[str, Any]:
    """Returns the arguments of a command by their names in its usage string."""
    options = {name: usage[start - 1] != "[" for name, start in (
        (found[1], found.start()) for found in re.finditer(r"--([a-z]+) <", usage))}
    named = re.search(r"(?<!\S)<([a-z]+)>", re.sub(r"--[a-z]+ <[a-z]+>", "", usage))
    given: dict[str, Any] = {}
    left = list(words)
    while left:
        word = left.pop(0)
        name, equal, value = word.removeprefix("--").partition("=")
        if not word.startswith("--") and named and named[1] not in given:
            given[named[1]] = word
        elif word.startswith("--") and name in options and name not in given and (equal or left):
            given[name] = value if equal else left.pop(0)
        else:
            raise Refusal(INVALID, msg("usage_wrong", word, usage))
    missing = next((name for name in (*([named[1]] if named else []), *(name for name, needed in options.items() if needed))
                    if name not in given), None)
    if missing:
        raise Refusal(INVALID, msg("usage_wrong", missing, usage))
    return given


def _warn(text: str) -> None:
    print(f"ah: {text}", file=sys.stderr)
