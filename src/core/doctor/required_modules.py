"""Required slots are filled and extension counts are within limits."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.checks import finding, required_modules


def check(config: Config) -> Iterator[Finding]:
    """Checks the extensions of every module."""
    yield from (finding("core/required-modules", text) for text in required_modules(config))
