"""Gate issue-dev.verify/definition-of-done: requirements that stay are done with evidence."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api.types import StepGateInput

from ....gates.requirements import kept, told
from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


def _problems(input: StepGateInput) -> Iterator[str]:
    given = told(input["report"])
    for item in kept(input["requirements"]):
        answer = given.get(item["id"])
        if answer is None or answer["status"] != "done" or not answer["evidence"]:
            yield msg("requirement_open", item["id"], item["text"])
