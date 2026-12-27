"""Reports whether base branch protection requires a project CI job and MR approval."""

from collections.abc import Iterator

from core.api import Finding, config

from ..hosting.client import Client, Refused, segment
from ..messages import msg


def check() -> Iterator[Finding]:
    """Tells what the protection of the base branch requires."""
    client = Client()
    project = client.call("GET", "")
    base = config.get("base") or project["default_branch"]
    protected = client.call("GET", f"/repository/branches/{segment(base)}")["protected"]
    approval: bool | None
    try:   # правил одобрения без Premium нет, а без токена GitLab не отдает ни их, ни настроек мержа
        approval = any(rule["approvals_required"] for rule in client.find("/approval_rules") or [])
    except Refused as refused:
        if refused.status not in (401, 403):
            raise
        approval = None if refused.status == 401 else False
    states = protected, project.get("only_allow_merge_if_pipeline_succeeds"), approval
    yield {"ruleId": "git.gitlab/branch-protection", "level": "note",
           "message": {"text": msg("gitlab_protection", base, *("unknown" if state is None else "yes" if state else "no" for state in states))}}
