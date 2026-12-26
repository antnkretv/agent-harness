"""Gate release.checks/ci-green: no CI job of the project has failed on the head."""

from core.api import GateResult
from core.api.types import GateInput
from engine.api import journal

from ....messages import msg


def gate(input: GateInput) -> GateResult:
    name = input["gate"]
    [*_, checked] = journal.read(types=["engine/step.finished"], step="checks")
    output = checked["data"]["output"]
    if output["state"] != "failure":
        return {"gate": name, "status": "success"}
    failed = ", ".join(f"{job['name']} ({job['url']})" for job in output["jobs"] if job["state"] == "failure")
    return {"gate": name, "status": "failure", "findings": [{"ruleId": name, "message": {"text": msg("checks_failed", failed)}}]}
