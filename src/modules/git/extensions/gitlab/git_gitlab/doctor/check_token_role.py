"""Token source and Maintainer role."""

from collections.abc import Iterator

from core.api import Finding, config

from ..hosting.client import Client
from ..messages import msg

_RULE = "git.gitlab/token-role"
_MAINTAINER = 40


def check() -> Iterator[Finding]:
    """Names a token that is absent or has a lower role."""
    client, source = Client(), config.source("git.token")["source"]
    if not client.settings.get("token"):
        yield {"ruleId": _RULE, "message": {"text": msg("gitlab_token_absent")}, "properties": {"fix": "ah config set git.token"}}
        return
    member = client.find(f"/members/all/{client.user()['id']}") or {}
    if member.get("access_level", 0) < _MAINTAINER:
        yield {"ruleId": _RULE, "message": {"text": msg("gitlab_token_role", source, client.project)}}
