"""Branches matching git release-branch and hotfix-branch are protected."""

from collections.abc import Iterator

from core.api import Finding

from ..api import setup
from ..files import runs
from ..messages import msg


def check() -> Iterator[Finding]:
    for mask in setup.unprotected() if runs.triggers() else []:
        yield {"ruleId": "cicd.gitlab-ci/protected-branches", "message": {"text": msg("gitlab_branch_open", mask)}}
