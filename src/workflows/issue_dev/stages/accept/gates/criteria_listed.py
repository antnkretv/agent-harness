"""Gate issue-dev.accept/criteria-listed: a human gets a check for every requirement that stays."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api.types import StepGateInput

from ....gates.requirements import kept
from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


def _problems(input: StepGateInput) -> Iterator[str]:
    checked = {item.get("requirement") for item in input["report"]["data"]["criteria"] if item.get("check", "").strip()}
    yield from (msg("requirement_no_check", item["id"], item["text"]) for item in kept(input["requirements"]) if item["id"] not in checked)
