"""Enabled modules work in the install mode from .git/info/exclude."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.checks import finding
from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Names enabled modules that do not work in the install mode."""
    yield from (finding("core/mode", msg("module_wrong_mode", module.id, config.mode))
                for module in config.enabled.values() if not module.works_in(config.mode))
