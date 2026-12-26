"""git.take: puts the branch of a task into its own working copy."""

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..repo import copies, local
from ..types import TakeIn, TakeOut


def take(i: TakeIn) -> ActionResult[TakeOut]:
    branch = i["branch"]
    copy = local.copy_of(branch)
    if copy is None:
        copies.put_apart(branch)
    elif copy != copies.tree(branch):
        raise ApiError(msg("branch_elsewhere", branch, copy))
    return {"status": "success", "data": {"taskDir": copies.directory(branch)}}
