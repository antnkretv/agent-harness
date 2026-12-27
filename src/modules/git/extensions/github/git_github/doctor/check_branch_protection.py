"""Reports whether base branch protection requires a project CI job and PR approval."""

from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

from core.api import Finding, config

from ..hosting.client import Client, Refused
from ..messages import msg


def check() -> Iterator[Finding]:
    """Tells what the protection of the base branch requires."""
    client = Client()
    base = config.get("base") or client.call("GET", "")["default_branch"]
    path = f"/branches/{quote(base)}"
    rules = _allowed(client, f"/rules{path}") or []
    branch = client.call("GET", path)
    checks = branch.get("protection", {}).get("required_status_checks", {})
    job = any(rule["type"] == "required_status_checks" for rule in rules) or bool(checks.get("contexts") or checks.get("checks"))
    approval = "yes" if any(rule.get("parameters", {}).get("required_approving_review_count") for rule in rules) else "no"
    if approval == "no" and branch["protected"]:
        protection = _allowed(client, f"{path}/protection")
        reviews = (protection or {}).get("required_pull_request_reviews", {})
        approval = "unknown" if protection is None else "yes" if reviews.get("required_approving_review_count") else "no"
    yield {"ruleId": "git.github/branch-protection", "level": "note",
           "message": {"text": msg("github_protection", base, "yes" if job else "no", approval)}}


# Защиту целиком видит только администратор, остальным GitHub отвечает 403 или 404. Без нее 404 называет причину.
# У закрытого репозитория на бесплатном тарифе правил нет.
def _allowed(client: Client, path: str) -> Any:
    """Returns the answer to a read, None when it is not allowed."""
    try:
        return client.call("GET", path)
    except Refused as refused:
        if refused.status not in (403, 404):
            raise
        return {} if "Branch not protected" in str(refused) else None
