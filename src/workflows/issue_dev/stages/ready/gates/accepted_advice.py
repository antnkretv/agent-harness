"""Gate issue-dev.ready/accepted-advice: files of the accepted advice are in the diff of the branch."""

from collections.abc import Iterator

from core.api import GateResult
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], _problems(input))


# Голову, на которой ревью дало совет, этапу не передают, поэтому дифф - всей ветки.
def _problems(input: StepGateInput) -> Iterator[str]:
    for item in input["report"]["data"]["advice"]:
        files = item.get("files", [])
        left = [path for path in files if path not in input["files"]]
        if left or not files:
            yield msg("advice_open", item.get("advice", ""), ", ".join(left) or "files")
