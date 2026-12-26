"""Webhook for label and mention triggers exists."""

from collections.abc import Iterator

from core.api import Finding

from ..api import setup
from ..messages import msg


def check() -> Iterator[Finding]:
    if not setup.hooked():
        yield {"ruleId": "cicd.gitlab-ci/webhook", "message": {"text": msg("gitlab_webhook_absent")}, "properties": {"fix": "ah sync"}}
