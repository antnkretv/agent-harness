"""The ah cicd check step is in project CI or ah-check.yml exists."""

from collections.abc import Iterator

from core.api import Finding

from ..files import project
from ..messages import msg


def check() -> Iterator[Finding]:
    if not project.checked():
        step = project.filled(project.template("snippets/ah-check-step.yml"), {})
        yield {"ruleId": "cicd.github-actions/ci-step", "message": {"text": msg("github_check_missing", step)}}
