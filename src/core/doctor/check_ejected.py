"""Ejected copy differs from the built-in text."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.eject import differing
from ..messages import msg
from .shared import finding


def check(config: Config) -> Iterator[Finding]:
    """Names copies in .ah/ that differ from the kit."""
    for copy, _ in differing(config):
        path = copy.relative_to(config.project.root).as_posix()
        yield finding("core/ejected", msg("ejected_differs"), path=path)
