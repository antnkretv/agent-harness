"""Gate issue-dev/requirements-covered: every line of the task is in a requirement or in the context."""

import re
from collections.abc import Iterator

from core.api import GateResult
from engine.api.types import StepGateInput

from ..messages import msg
from .quotes import lines, plain
from .result import result

_MARKER = re.compile(r"(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Строку могут поделить несколько цитат: в счет идет то, что от нее осталось.
def _problems(input: StepGateInput) -> Iterator[str]:
    if not input["requirements"]:
        yield msg("requirements_none")
    quotes = [plain(text) for text in (*(item["quote"] for item in input["requirements"]), *input["report"]["data"]["context"])]
    quotes = sorted(filter(None, quotes), key=len, reverse=True)
    for line in lines(input.get("task", "")):
        left = _MARKER.sub("", line, count=1) if _MARKER.match(line) else line
        if any(left in quote for quote in quotes):
            continue
        for quote in quotes:
            left = left.replace(quote, " ")
        if re.search(r"\w", left):
            yield msg("line_not_covered", line)
