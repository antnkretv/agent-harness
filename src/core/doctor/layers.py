"""Every setting is in a layer allowed to set it."""

from collections.abc import Iterator

from ..api.types import Finding
from ..checks.shared import finding
from ..config.effective import Config


def check(config: Config) -> Iterator[Finding]:
    """Names settings in a wrong layer."""
    yield from (finding("core/layers", text) for text in config.violations)
