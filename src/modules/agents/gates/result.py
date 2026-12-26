"""Findings of the module and results of its gates."""

from collections.abc import Iterable

from core.api import Finding, GateResult


def finding(rule: str, text: str, *paths: str, fix: str | None = None) -> Finding:
    """Builds a finding of a gate, a doctor check or an action."""
    found: Finding = {"ruleId": rule, "message": {"text": text}}
    if paths:
        found["locations"] = [{"physicalLocation": {"artifactLocation": {"uri": path}}} for path in paths]
    if fix:
        found["properties"] = {"fix": fix}
    return found


def result(gate: str, findings: Iterable[Finding]) -> GateResult:
    """Builds the result of a gate."""
    found = list(findings)
    return {"gate": gate, "status": "failure", "findings": found} if found else {"gate": gate, "status": "success"}
