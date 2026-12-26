"""git.handoff: frees the branch of a task from its working copy."""

from core.api import ActionResult

from ..repo import local
from ..types import HandoffIn, HandoffOut


def handoff(i: HandoffIn) -> ActionResult[HandoffOut]:
    branch = i["branch"]
    local.head_of(branch)
    copy = local.copy_of(branch)
    if copy:
        local.require_clean(copy)
        local.git("switch", "--quiet", "--detach", cwd=copy)
    return {"status": "success", "data": {"takeCommand": f"ah git take {branch}"}}
