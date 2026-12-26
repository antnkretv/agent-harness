"""Token source and scopes for reading and writing PRs, labels and comments."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
