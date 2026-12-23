"""The ah cicd check step is in project CI or ah-check.yml exists."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
