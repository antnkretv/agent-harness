"""git.sync-base: merges origin and the base into a branch."""

from core.api import ActionResult

from ..repo import history, local, merging
from ..types import SyncBaseIn, SyncBaseOut


def sync_base(i: SyncBaseIn) -> ActionResult[SyncBaseOut]:
    branch, base = i["branch"], i["base"]
    local.require_here(branch)
    conflicts = merging.conflicts()
    if not merging.begun():
        local.fetch()
        onto = local.at_origin(base)
        local.note_base(branch, base)
        history.note_origin(branch, base)
        for head in filter(None, (local.remote(branch), onto)):
            conflicts = merging.merge(head)
            if conflicts:
                break
    return {"status": "success", "data": {"head": local.head_of(branch), "conflicts": conflicts}}
