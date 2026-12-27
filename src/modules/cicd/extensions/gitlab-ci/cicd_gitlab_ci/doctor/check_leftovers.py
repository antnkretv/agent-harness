"""GitLab keeps no webhook and no schedule of removed triggers."""

from collections.abc import Iterator

from core.api import Finding
from core.api.types import ApiError

from ..api import client, setup
from ..files import runs
from ..messages import msg


# О нехватке токена при строках triggers говорят проверки webhook и schedule, без строк он и не нужен.
def check() -> Iterator[Finding]:
    if not client.token():
        return
    try:
        names = [name for name, _ in setup.spare()]
    except ApiError:
        if runs.triggers():
            raise
        return
    if names:
        yield {"ruleId": "cicd.gitlab-ci/leftovers", "message": {"text": msg("gitlab_left", ", ".join(names))}, "properties": {"fix": "ah sync"}}
