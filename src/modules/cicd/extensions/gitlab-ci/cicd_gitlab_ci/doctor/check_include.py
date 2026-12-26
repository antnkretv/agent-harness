""".gitlab-ci.yml includes .gitlab/ci/ah-run.yml when triggers are set."""

from collections.abc import Iterator

from core.api import Finding

from ..files import entry, runs
from ..messages import msg


def check() -> Iterator[Finding]:
    if runs.triggers() and not entry.includes_runs():
        yield {"ruleId": "cicd.gitlab-ci/include", "message": {"text": msg("gitlab_include_missing", entry.include())}}
