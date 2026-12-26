"""Test kinds of the tests setting match their types and their scenarios and programs exist."""

from collections.abc import Iterator

from core.api import Finding


def check() -> Iterator[Finding]:
    """Names test kinds that cannot run."""
    raise NotImplementedError
