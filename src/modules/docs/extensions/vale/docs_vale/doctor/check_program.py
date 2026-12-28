"""Vale is installed."""

from collections.abc import Iterator

from core.api import Finding, process

from ..messages import msg


def check() -> Iterator[Finding]:
    if process.missing("vale"):
        yield {"ruleId": "docs.vale/program", "message": {"text": msg("vale_absent")}, "properties": {"fix": "ah install"}}
