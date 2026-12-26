"""git.cleanup: removes merged branches with their working copies."""

import os
import shutil
from pathlib import Path

from core.api import ActionResult

from ..repo import copies, history, local
from ..types import CleanupIn, CleanupOut


def cleanup(i: CleanupIn) -> ActionResult[CleanupOut]:
    data: CleanupOut = {"removed": [], "kept": []}
    # Копия, из которой зовут, может быть удалена.
    clone = local.main_clone().resolve()
    os.chdir(clone)
    local.fetch()
    local.git("worktree", "prune")
    for branch in i["merged"]:
        if local.local(branch):
            data["removed" if _removed(branch, clone) else "kept"].append(branch)
        else:
            local.forget(branch)   # остаток оборванной уборки
    return {"status": "success", "data": data}


def _removed(branch: str, clone: Path) -> bool:
    """Removes a branch whose head its base holds and whose working copy belongs to the kit."""
    base, copy, tree = local.base_of(branch), local.copy_of(branch), copies.tree(branch)
    if not local.remote(base):   # базу после мержа удалили
        base = local.known_base()
    onto, known = local.remote(base), local.copies()
    # Отданная копия стоит без ветки, но правки в ней остаются.
    if copy not in (None, clone, tree) or any(local.edited(path) for path in {copy, tree} & {*known}):
        return False
    if not onto or not history.kept_in(onto, local.head_of(branch)):
        return False
    # В отданной копии человек мог поставить свою ветку или закоммитить без ветки.
    if tree in known and copy != tree and (known[tree] or not history.kept_in(onto, local.git("rev-parse", "HEAD", cwd=tree))):
        return False
    if copy == clone:
        local.leave(clone, base)
        local.attempt("merge", "--quiet", "--ff-only", onto)
    if tree in known and not local.attempt("worktree", "remove", "--force", str(tree))[0]:   # копию запер человек
        return False
    shutil.rmtree(clone / copies.directory(branch), ignore_errors=True)
    local.forget(branch)
    return True
