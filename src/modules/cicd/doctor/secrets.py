"""Secrets named in the config exist in CI."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
