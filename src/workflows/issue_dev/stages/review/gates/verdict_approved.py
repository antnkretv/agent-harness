"""Gate issue-dev.review/verdict-approved: every reviewer of the round has approved, or the round in CI has."""

from typing import Any

from core.api import GateResult
from engine.api import journal
from engine.api.types import StepGateInput

from ....gates.result import result
from ....messages import msg


def gate(input: StepGateInput) -> GateResult:
    output, reviewers = _answer()
    if output is None:
        return {"gate": input["gate"], "status": "error", "cause": msg("verdict_none")}
    verdicts = {name: output["verdicts"].get(name, "") for name in reviewers}
    if "blocked" in (output["verdict"], *verdicts.values()):
        body = output["body"]
        return {"gate": input["gate"], "status": "error", "cause": msg("review_blocked", body if isinstance(body, str) else body["tail"])}
    against = [msg("reviewer_against", name, verdict or "-") for name, verdict in verdicts.items() if verdict != "approve"]
    if not against and output["verdict"] != "approve":
        against = [msg("round_against", output["verdict"])]
    return result(input["gate"], against)


# Круг в CI отдает только общий вердикт, его проверяющих запуск не знает.
def _answer() -> tuple[dict[str, Any] | None, list[str]]:
    """Returns the last answer of a round in this visit to the place with its reviewers."""
    output, reviewers = None, []
    for event in journal.read(types=["engine/stage.started", "engine/step.started", "engine/step.finished"]):
        step, data = event.get("step"), event["data"]
        if event["type"] == "engine/stage.started":
            output = None
        elif event["type"] == "engine/step.started" and step == "round":
            reviewers = [name.rpartition("/")[2] for name in data["input"]["reviewers"]]
        elif event["type"] == "engine/step.finished" and step in ("round", "wait-ci"):
            output = data["output"]
            reviewers = reviewers if step == "round" else []
    return output, reviewers
