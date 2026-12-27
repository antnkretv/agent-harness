"""Gate issue-dev.finish/change-merged: the closed PR has been merged."""

from core.api import GateResult
from engine.api import data
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


# Гейт идет, только когда PR закрыли без мержа.
def gate(input: StepGateInput) -> GateResult:
    return result(input["gate"], [msg("change_closed", data.read("change"), "ah workflow run issue-dev --stage finish")])
