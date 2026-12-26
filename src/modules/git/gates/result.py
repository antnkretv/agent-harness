"""Findings and results of the gates."""

from collections.abc import Iterable

from core.api import Finding, GateResult


def finding(gate: str, text: str, path: str | None = None) -> Finding:
    """Builds a finding of a gate."""
    found: Finding = {"ruleId": gate, "message": {"text": text}}
    if path:
        found["locations"] = [{"physicalLocation": {"artifactLocation": {"uri": path}}}]
    return found


def result(gate: str, findings: Iterable[Finding]) -> GateResult:
    """Builds the result of a gate."""
    found = list(findings)
    return {"gate": gate, "status": "failure", "findings": found} if found else {"gate": gate, "status": "success"}
