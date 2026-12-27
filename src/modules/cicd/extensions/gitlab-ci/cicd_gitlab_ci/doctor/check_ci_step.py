"""The ah cicd check job is in the project .gitlab-ci.yml."""

from collections.abc import Iterator

from core.api import Finding, config

from ..files import project
from ..messages import msg


def check() -> Iterator[Finding]:
    if not project.checked():
        job = project.filled(project.template("snippets/ah-check-step.yml"), {"image": config.settings("cicd.gitlab-ci")["image"]})
        yield {"ruleId": "cicd.gitlab-ci/ci-step", "message": {"text": msg("gitlab_check_missing", job)}}
