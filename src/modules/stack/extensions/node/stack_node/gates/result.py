"""Findings and results of the gates."""

from collections.abc import Iterable

from core.api import Finding, GateResult


def finding(gate: str, text: str, path: str, line: int = 0) -> Finding:
    """Builds a finding of a gate in a file."""
    found: Finding = {"ruleId": gate, "message": {"text": text},
                      "locations": [{"physicalLocation": {"artifactLocation": {"uri": path}}}]}
    if line:
        found["locations"][0]["physicalLocation"]["region"] = {"startLine": line}
    return found


def result(gate: str, findings: Iterable[Finding]) -> GateResult:
    """Builds the result of a gate."""
    found = list(findings)
    return {"gate": gate, "status": "failure", "findings": found} if found else {"gate": gate, "status": "success"}
