"""Gate issue-dev/feedback-resolved: every remark of a human has a kind and an answer of this kind."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from core.api import GateResult
from engine.api import data
from engine.api.types import StepGateInput

from ..messages import msg
from .quotes import lines, plain, quoted
from .result import result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


def _problems(input: StepGateInput) -> Iterator[str]:
    feedback, given = data.read("feedback") or "", input["report"]["data"]
    quotes = [quote for item in given["findings"] if (quote := plain(item.get("quote", "")))]
    for line in lines(feedback):
        if not any(quote in line or line in quote for quote in quotes):
            yield msg("remark_missed", line)
    requirements = {item["id"]: item["quote"] for item in input["requirements"]}
    for item in given["findings"]:
        if problem := _unanswered(item, feedback, requirements, given["tasks"]):
            yield problem


def _unanswered(item: Mapping[str, Any], feedback: str, requirements: Mapping[int, str], tasks: Iterable[Mapping[str, Any]]) -> str | None:
    """Returns what the answer to a remark lacks."""
    quote, number = item.get("quote", ""), item.get("requirement", 0)
    if not quoted(quote, feedback):
        return msg("remark_not_quoted", quote)
    match item.get("kind"):
        case "missed":
            return None if quoted(requirements.get(number, ""), feedback) else msg("remark_needs_new", quote)
        case "defect":
            return None if number in requirements else msg("remark_needs_requirement", quote)
        case "question":
            return None if item.get("answer", "").strip() else msg("remark_needs_answer", quote)
        case "outside":
            return None if any(plain(task.get("quote", "")) == plain(quote) for task in tasks) else msg("remark_needs_task", quote)
    return msg("remark_needs_kind", quote)
