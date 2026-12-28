"""Token can read and write project issues."""

from collections.abc import Iterator
from urllib.parse import urlencode

from core.api import Finding

from ..issues import api
from ..messages import msg

_NEEDED = ("BROWSE_PROJECTS", "CREATE_ISSUES", "EDIT_ISSUES", "ADD_COMMENTS", "ASSIGN_ISSUES", "TRANSITION_ISSUES", "LINK_ISSUES")


def check() -> Iterator[Finding]:
    """Names permissions the account of the token lacks."""
    project = api.settings()["project"]
    query = urlencode({"projectKey": project, "permissions": ",".join(_NEEDED)})
    found = api.request("GET", f"mypermissions?{query}")["permissions"]
    missing = [name for name in _NEEDED if not found.get(name, {}).get("havePermission")]
    if missing:
        yield {"ruleId": "tracker.jira/token-scopes",
               "message": {"text": msg("jira_no_permissions", project, ", ".join(missing))}}
