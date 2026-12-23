"""Branches matching git release-branch and hotfix-branch are protected."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
