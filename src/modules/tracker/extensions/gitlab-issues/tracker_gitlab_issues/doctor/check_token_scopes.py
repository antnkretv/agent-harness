"""Token can read and write issues and notes."""

from collections.abc import Iterator

from core.api import Finding

from ..issues import api
from ..messages import msg


def check() -> Iterator[Finding]:
    """Names scopes of a token that cannot write."""
    api.project()   # с проектом на другом сервере токен не уходит
    scopes = api.request("GET", "personal_access_tokens/self")["scopes"]
    if "api" not in scopes:
        yield {"ruleId": "tracker.gitlab-issues/token-scopes",
               "message": {"text": msg("gitlab_issues_no_scope", ", ".join(scopes))}}
