"""git.commit: commits the diff of the working copy."""

from pathlib import Path

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..repo import local, merging, message
from ..types import CommitIn, CommitOut


def commit(i: CommitIn) -> ActionResult[CommitOut]:
    branch, issue = i["branch"], i.get("issue", "")
    local.require_here(branch)
    top, merge = local.top(), merging.begun()
    if merge and (left := _unresolved(top)):
        raise ApiError(msg("merge_unresolved", ", ".join(left)))
    local.git("add", "--all", cwd=top)
    if not merge and local.attempt("diff", "--cached", "--quiet")[0]:
        return {"status": "success", "data": {"commit": "", "title": "", "files": []}}
    fields = i.get("message", {})
    local.git("commit", "--quiet", "--message", message.compose(fields, branch, issue))
    files = local.names("diff", "--name-only", "--no-renames", "-z", "HEAD^", "HEAD")
    return {"status": "success", "data": {"commit": local.head_of(branch), "title": message.title(fields, issue), "files": files}}


# Агент правит файлы, а в индексе они остаются с конфликтом до коммита.
def _unresolved(top: Path) -> list[str]:
    """Returns files where the marks of a conflict are left."""
    return [name for name in merging.conflicts() if (top / name).is_file()
            and any(line.startswith(b"<<<<<<< ") for line in (top / name).read_bytes().splitlines())]
