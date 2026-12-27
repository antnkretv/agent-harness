"""Gate issue-dev.finish/change-merged: the PR is not closed without a merge."""

from core.api import GateResult
from engine.api import data, journal
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


# Гейт с записью в checks идет и на других этапах, где PR еще не спрашивали.
def gate(input: StepGateInput) -> GateResult:
    asked = [event["data"]["output"] for event in journal.read(types=["engine/step.finished"])
             if event.get("step") in ("opened", "merge-human")]
    closed = asked and asked[-1]["state"] == "closed"
    return result(input["gate"], [msg("change_closed", data.read("change"), data.read("branch"),
                                      "ah workflow run issue-dev --stage finish")] if closed else [])
