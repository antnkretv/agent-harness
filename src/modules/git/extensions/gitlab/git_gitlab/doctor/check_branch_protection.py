"""Reports whether base branch protection requires a project CI job and MR approval."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
