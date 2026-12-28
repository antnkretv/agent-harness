"""Token source and scopes for reading and writing PRs, labels and comments."""

from collections.abc import Iterator

from core.api import Finding, config

from ..hosting.client import Client, parsed
from ..messages import msg

_RULE = "git.github/token-scopes"


def check() -> Iterator[Finding]:
    """Names a token that is absent or cannot write."""
    client, source = Client(), config.source("git.token")["source"]
    if not client.settings.get("token"):
        yield {"ruleId": _RULE, "message": {"text": msg("github_token_absent")}, "properties": {"fix": "ah config set git.token"}}
        return
    answer = client.send("GET", "")
    repository = parsed("GET", client.repo, answer)
    # Области есть только у классического токена, у остальных заголовок пуст.
    scopes = answer["headers"].get("x-oauth-scopes")
    if scopes and not {"repo", "public_repo"} & {scope.strip() for scope in scopes.split(",")}:
        yield {"ruleId": _RULE, "message": {"text": msg("github_token_scope", source, scopes)}}
    elif not repository.get("permissions", {}).get("push", True):
        yield {"ruleId": _RULE, "message": {"text": msg("github_token_read_only", source, client.repo)}}
