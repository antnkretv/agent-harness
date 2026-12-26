"""The setting versionField can find the version in a file that is not JSON."""

import re
from collections.abc import Iterator

from core.api import Finding, config

from ..messages import msg

_SETTINGS = "workflows.release.settings"


def check() -> Iterator[Finding]:
    """Names a field that is not a regular expression with one group."""
    file, field = config.get(f"{_SETTINGS}.versionFile"), config.get(f"{_SETTINGS}.versionField")
    if file and not file.endswith(".json") and not _finds(field):
        yield {"ruleId": "release/version-field", "message": {"text": msg("version_field_wrong", f"{_SETTINGS}.versionField", field, file)}}


def _finds(field: str) -> bool:
    try:
        return re.compile(field).groups == 1
    except re.error:
        return False
