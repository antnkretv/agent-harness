"""GitLab keeps no webhook and no schedule of removed triggers."""

from collections.abc import Iterator

from core.api import Finding

from ..api import client, setup
from ..messages import msg


# О нехватке токена при строках triggers говорят проверки webhook и schedule.
def check() -> Iterator[Finding]:
    if client.token() and (names := [name for name, _ in setup.spare()]):
        yield {"ruleId": "cicd.gitlab-ci/leftovers", "message": {"text": msg("gitlab_left", ", ".join(names))}, "properties": {"fix": "ah sync"}}
