"""Write token has the Workflows permission when ah-run.yml is written via API."""

from collections.abc import Iterator

from core.api import Finding

from ..api import client
from ..files import runs
from ..messages import msg


# Права называет только классический токен.
def check() -> Iterator[Finding]:
    if runs.triggers():
        scopes = client.answer("GET", "")["headers"].get("x-oauth-scopes")
        if scopes and "workflow" not in scopes.replace(" ", "").split(","):
            yield {"ruleId": "cicd.github-actions/actions-workflows-token", "message": {"text": msg("github_actions_token_scope")}}
