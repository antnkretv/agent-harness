"""Result of a gate of the workflow."""

from collections.abc import Iterable

from core.api import Finding, GateResult


def result(gate: str, texts: Iterable[str]) -> GateResult:
    """Builds the result of a gate from the texts of its findings."""
    found: list[Finding] = [{"ruleId": gate, "message": {"text": text}} for text in texts]
    return {"gate": gate, "status": "failure", "findings": found} if found else {"gate": gate, "status": "success"}
