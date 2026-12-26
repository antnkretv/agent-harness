"""Gate issue-dev.ready/ci-green: no CI job of the project has failed on the head."""

from core.api import GateResult
from engine.api import journal
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    [*_, checked] = journal.read(types=["engine/step.finished"], step="ci")
    output = checked["data"]["output"]
    failed = ", ".join(f"{job['name']} ({job['url']})" for job in output["jobs"] if job["state"] == "failure")
    return result(input["gate"], [msg("ci_failed", failed)] if output["state"] == "failure" else [])
