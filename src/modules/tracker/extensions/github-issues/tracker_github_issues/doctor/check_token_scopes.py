"""Token can read and write issues."""

from collections.abc import Iterator

from core.api import Finding

from ..issues import api
from ..messages import msg


# Права токена fine-grained GitHub нигде не называет. Запрос без заголовка задачу не создает: с правами на него отвечают
# 422, без прав - 403 или 404.
def check() -> Iterator[Finding]:
    """Names the refusal of a write."""
    try:
        api.request("POST", api.path(), {})
    except api.Refused as refused:
        if refused.status != 422:
            yield {"ruleId": "tracker.github-issues/token-scopes",
                   "message": {"text": msg("github_issues_no_write", api.repo(), refused)}}
