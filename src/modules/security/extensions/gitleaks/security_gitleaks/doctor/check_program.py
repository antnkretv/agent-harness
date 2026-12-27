"""The program of the gate is installed."""

from collections.abc import Iterator

from core.api import Finding, gates, process

from ..messages import msg

_GATE = "security.gitleaks/secrets"


# core/gate-tools гейты на Python не смотрит.
def check() -> Iterator[Finding]:
    """Names gitleaks when the gate cannot start it."""
    if _GATE in gates.declared() and process.missing("gitleaks"):
        yield {"ruleId": "security.gitleaks/program", "message": {"text": msg("gitleaks_missing", _GATE)},
               "properties": {"fix": "ah install"}}
