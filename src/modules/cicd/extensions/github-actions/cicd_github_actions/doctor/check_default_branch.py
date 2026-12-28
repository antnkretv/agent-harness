"""Default branch is the base branch."""

from collections.abc import Iterator

from core.api import Finding, config

from ..api import client
from ..files import runs
from ..messages import msg


def check() -> Iterator[Finding]:
    base = config.get("base")
    if base and runs.triggers() and (default := client.default_branch()) != base:
        yield {"ruleId": "cicd.github-actions/default-branch", "message": {"text": msg("github_branch_differs", default, base)}}
