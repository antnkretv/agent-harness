"""Gate issue-dev.review/changes-named: a round that asks for changes names them."""

from core.api import GateResult
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


# С записью в checks гейт идет и на шагах без вердикта.
def gate(input: StepGateInput) -> GateResult:
    given = input["report"]["data"]
    asked = "changes" in (given.get("verdict"), *given.get("verdicts", {}).values())
    return result(input["gate"], [msg("changes_unnamed")] if asked and not given["findings"] else [])
