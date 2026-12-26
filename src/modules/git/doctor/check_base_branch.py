"""Base branch exists on the hosting."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
