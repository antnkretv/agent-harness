"""Gate diagnose.diagnose/queries-traced: servers of the evidence were called on the step."""

from collections.abc import Iterator

from core.api import Finding, GateResult
from engine.api import journal
from engine.api.types import StepGateInput

from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    name = input["gate"]
    found: list[Finding] = [{"ruleId": name, "message": {"text": text}} for text in _problems(input)]
    return {"gate": name, "status": "failure", "findings": found} if found else {"gate": name, "status": "success"}


# Прокси пишет сервер и инструмент, самого запроса в журнале нет.
def _problems(input: StepGateInput) -> Iterator[str]:
    evidence = input["report"]["data"]["evidence"]
    if not evidence:
        yield msg("diagnosis_no_evidence")
    called = {event["data"]["server"] for event in journal.read(types=["tools/mcp.called"], step=input["step"]) if event["data"]["allowed"]}
    for server in dict.fromkeys(item.get("server", "") for item in evidence):
        if server not in called:
            yield msg("server_not_called", server)
