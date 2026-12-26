"""The ah cicd check job is in the project .gitlab-ci.yml."""

from collections.abc import Iterator

from core.api import Finding

from ..files import project
from ..messages import msg


def check() -> Iterator[Finding]:
    if not project.checked():
        yield {"ruleId": "cicd.gitlab-ci/ci-step", "message": {"text": msg("gitlab_check_missing", project.check_job())}}
