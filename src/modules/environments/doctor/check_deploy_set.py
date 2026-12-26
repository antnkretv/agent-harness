"""Environments of deploy triggers set the deploy field."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
