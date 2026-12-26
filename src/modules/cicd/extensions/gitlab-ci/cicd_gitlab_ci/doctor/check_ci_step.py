"""The ah cicd check job is in the project .gitlab-ci.yml."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
