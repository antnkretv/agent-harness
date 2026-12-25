""".gitlab/ci/ah-run.yml matches triggers."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
