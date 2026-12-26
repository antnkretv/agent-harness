"""Advice to connect comments about jobs of the kit."""

from core.api import Finding, config

from ..messages import msg


# Без этого раздела о сбое агента в CI видно только в журнале задания.
def missing() -> list[Finding]:
    """Returns advice when nothing in the config tells the PR about a failed agent."""
    if config.get("notify") is not None:
        return []
    return [{"ruleId": "cicd/init", "level": "note", "message": {"text": msg("notify_missing")}}]
