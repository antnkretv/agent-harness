"""Rules and skills in directories the selected agents read are in the registry."""

from collections.abc import Iterator

from core.api import Finding


def check() -> Iterator[Finding]:
    """Names files outside of the registry."""
    raise NotImplementedError
