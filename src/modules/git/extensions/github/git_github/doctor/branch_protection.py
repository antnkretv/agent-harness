"""Reports whether base branch protection requires a project CI job and PR approval."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
