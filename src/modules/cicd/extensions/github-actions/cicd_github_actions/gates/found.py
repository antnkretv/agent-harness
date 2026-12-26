"""Findings of the gates of the extension."""

from collections.abc import Iterable

from core.api import Finding, GateResult, context

from ..files import project

ACTIONS = (*project.MASKS, ".github/actions/**/action.yml", ".github/actions/**/action.yaml")


def finding(gate: str, text: str, file: str, line: int) -> Finding:
    """Returns a finding at a line of a file."""
    return {"ruleId": gate, "message": {"text": text}, "locations": [
        {"physicalLocation": {"artifactLocation": {"uri": file}, "region": {"startLine": line}}}]}


def result(gate: str, findings: Iterable[Finding]) -> GateResult:
    """Returns the result of a gate."""
    found = list(findings)
    return {"gate": gate, "status": "failure", "findings": found} if found else {"gate": gate, "status": "success"}


def changed(files: Iterable[str]) -> dict[str, str]:
    """Returns texts of changed workflows and actions by path."""
    return project.texts(context.matching(files, ACTIONS))
