"""Schedule for schedule triggers exists."""

from collections.abc import Iterator

from core.api import Finding

from ..api import setup
from ..messages import msg


def check() -> Iterator[Finding]:
    for line, cron in setup.unscheduled():
        yield {"ruleId": "cicd.gitlab-ci/schedule", "message": {"text": msg("gitlab_schedule_absent", line, setup.schedule_name(line), cron)}}
