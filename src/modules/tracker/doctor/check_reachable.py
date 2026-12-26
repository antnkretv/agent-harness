"""Tracker answers with the configured token."""

from collections.abc import Iterator

from core.api import Finding, call, config

from ..messages import msg


def check() -> Iterator[Finding]:
    """Names the cause when a search fails."""
    if not any("find" in declaration.get("actions", []) for declaration in config.extensions("tracker").values()):
        return
    result = call("tracker.find", {"label": "ah", "status": "open"})   # фильтр держит ответ коротким
    if result["status"] == "error":
        yield {"ruleId": "tracker/reachable", "message": {"text": msg("issue_search_failed", result["cause"])}}
