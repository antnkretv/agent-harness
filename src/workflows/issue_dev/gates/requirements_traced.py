"""Gate issue-dev/requirements-traced: a requirement quotes the task or a reply of a human."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api import context, journal
from engine.api.types import StepGateInput

from ..messages import msg
from .quotes import quoted, whole
from .requirements import kept
from .result import result


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Требование с source: acceptance сверено, когда его добавили: ответ, который оно цитирует, мог прийти на другое место.
def _problems(input: StepGateInput) -> Iterator[str]:
    report, replies = input["report"], _replies()
    for new in report.get("added", []):
        if not any(quoted(new["quote"], reply) for reply in replies):
            yield msg("reply_not_quoted", new["quote"])
    if "requirements" not in report.get("data", {}):
        return
    before = {item["id"] for item in context.current()["requirements"]}
    for item in kept(input["requirements"]):
        checked = item.get("source") == "acceptance" and item["id"] in before
        if not checked and not any(quoted(item["quote"], text) for text in (input.get("task", ""), *replies)):
            yield msg("requirement_not_quoted", item["id"], item["quote"])


def _replies() -> list[str]:
    """Returns every remark of a human the steps of the place have taken."""
    given = [event["data"].get("input", {}).get("feedback") for event in journal.read(types=["engine/step.started"])]
    return [whole(text) for text in given if text]
