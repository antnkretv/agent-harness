""".gitlab-ci.yml includes .gitlab/ci/ah-run.yml when triggers are set."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
