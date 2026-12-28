"""Gate issue-dev.review/changes-named: a round that asks for changes names them."""

from core.api import GateResult
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


# С записью в checks гейт идет и на шагах без вердикта.
def gate(input: StepGateInput) -> GateResult:
    given = input["report"]["data"]
    said = (given.get("verdict"), *given.get("verdicts", {}).values())
    asked = "changes" in said and "blocked" not in said   # у сорванного круга вердикты остались с прошлого
    return result(input["gate"], [msg("changes_unnamed")] if asked and not given["findings"] else [])
