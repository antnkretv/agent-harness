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
    try:   # правил одобрения без Premium нет
        rules = client.find("/approval_rules") or []
    except Refused as refused:
        if refused.status != 403:
            raise
        rules = []
    states = protected, project["only_allow_merge_if_pipeline_succeeds"], any(rule["approvals_required"] for rule in rules)
    yield {"ruleId": "git.gitlab/branch-protection", "level": "note",
           "message": {"text": msg("gitlab_protection", base, *("yes" if state else "no" for state in states))}}
