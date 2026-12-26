"""Gate issue-dev/requirements-covered: every line of the task is in a requirement or in the context."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api.types import StepGateInput

from ..messages import msg
from .quotes import left
from .result import result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


def _problems(input: StepGateInput) -> Iterator[str]:
    if not input["requirements"]:
        yield msg("requirements_none")
    quotes = (*(item["quote"] for item in input["requirements"]), *input["report"]["data"]["context"])
    yield from (msg("line_not_covered", line) for line in left(input.get("task", ""), quotes))
