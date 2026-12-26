"""Default branch is the base branch."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
