"""git.start: finds or creates the branch of a task and puts it into a working copy."""

import re

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..repo import copies, history, local, merging, refs
from ..types import StartIn, StartOut


def start(i: StartIn) -> ActionResult[StartOut]:
    base = i["base"] or local.base_branch()
    local.fetch()
    if not local.remote(base):   # в нее откроют PR
        if not local.local(base):
            raise ApiError(msg("base_absent", base))
        local.push(base)
    named = _name(i)
    branch = _of_issue(i.get("issue", ""), named) or named
    _stand(branch, base, _target(branch, base), i["worktree"])
    local.note_base(branch, base)
    history.note_origin(branch, base)
    data: StartOut = {"branch": branch, "base": base, "taskDir": copies.directory(branch)}
    if i["worktree"]:
        data["tree"] = f"{copies.directory(branch)}tree/"
    return {"status": "success", "data": data}


def _name(i: StartIn) -> str:
    """Returns the name of a new branch."""
    settings, issue = refs.settings(), i.get("issue", "")
    type_ = i.get("type") or settings["issueTypes"].get(i.get("issueType", ""), "chore")
    if type_ not in settings["commit-types"]:
        raise ApiError(msg("name_not_listed", type_, "commit-types", ", ".join(settings["commit-types"])))
    slug = refs.slug(i["summary"])
    if issue:
        slug = slug or issue.lower()   # без слага ключ в имени ветки не узнать
    else:
        slug = re.sub(r"^(\d+-)+", "", slug)   # число в начале читалось бы как ключ задачи
    if not slug:
        raise ApiError(msg("summary_no_slug", i["summary"]))
    return refs.render("branch-name", {
        "Type": type_, "Flow": settings["type-flows"].get(type_, "chore"), "IssueKey": issue, "IssueKeyLower": issue.lower(),
        "Slug": slug})


# Заголовок и тип задачи правят во время работы, а ветка остается прежней.
def _of_issue(issue: str, named: str) -> str | None:
    """Returns the branch an issue already has."""
    if not issue:
        return None
    listed = local.git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin").split()
    known = {ref.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/") for ref in listed}
    # Разбор имени читает настройки, поэтому ветки без ключа отсеяны до него.
    found = sorted(branch for branch in known if issue.upper() in branch.upper() and (ref := refs.parse("branch", branch))["valid"]
                   and ref["template"] == "branch-name" and ref.get("key") == issue.upper())
    if len(found) > 1 and named not in found:
        raise ApiError(msg("branches_of_issue", issue, ", ".join(found)))
    return named if named in found else next(iter(found), None)


def _stand(branch: str, base: str, target: str, apart: bool) -> None:
    """Puts a branch on a commit in a working copy."""
    copy, clone = local.copy_of(branch), local.main_clone().resolve()
    if copy == clone and apart:
        local.require_clean(clone)
        local.leave(clone, base)
        copy = None
    if copy and apart and copy != copies.tree(branch):
        raise ApiError(msg("branch_elsewhere", branch, copy))
    if copy:
        merging.merge(target, copy)
        return
    if not apart:
        local.require_clean(local.top())
    local.git("worktree", "prune")   # ветку копии, папку которой удалили, git считает занятой
    local.git("branch", "--quiet", "--no-track", "--force", branch, target)
    if apart:
        copies.put_apart(branch)
    else:
        local.git("switch", "--quiet", branch)


def _target(branch: str, base: str) -> str:
    """Returns the commit a branch has to stand on."""
    onto, here, there = local.remote(base), local.local(branch), local.remote(branch)
    # Расхождение с origin вольет sync-base.
    head = there if there and (not here or local.contains(there, here)) else here
    if not head or local.contains(onto, head):
        return onto
    # Шаблон без ветки в сообщении автора не называет.
    if history.foreign(onto, head, branch):
        raise ApiError(msg("branch_foreign", branch))
    return head
