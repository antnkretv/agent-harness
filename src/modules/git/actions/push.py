"""git.push: pushes a branch and never overwrites commits of others."""

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..repo import history, local, merging
from ..types import PushIn, PushOut


def push(i: PushIn) -> ActionResult[PushOut]:
    branch = i["branch"]
    local.fetch()
    there = local.remote(branch)
    known = history.note_origin(branch, local.base_of(branch))
    if there and not local.contains(local.head_of(branch), there):
        _take(branch, there)
    head = local.head_of(branch)
    if head != there:
        local.push(branch)
    if known:   # иначе чьи коммиты были на origin, проверит squash: он базу знает
        local.note_pushed(branch, head)
    return {"status": "success", "data": {"head": head}}


def _take(branch: str, there: str) -> None:
    """Merges the commits of origin or leaves the branch as it was."""
    local.require_here(branch)
    if merging.begun():
        raise ApiError(msg("merge_open"))
    try:
        merging.merge(there)
    finally:
        if merging.begun():
            local.git("merge", "--abort")
    if not local.contains(local.head_of(branch), there):
        raise ApiError(msg("push_conflict", branch))
