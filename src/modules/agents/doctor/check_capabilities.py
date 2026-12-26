"""Enabled agents send the hook events that gates need."""

from collections.abc import Iterator

from core.api import Finding


def check() -> Iterator[Finding]:
    """Names gates that an enabled agent cannot serve."""
    raise NotImplementedError
