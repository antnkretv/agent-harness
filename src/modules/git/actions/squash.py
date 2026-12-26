"""git.squash: makes one commit of a branch."""

from core.api import ActionResult
from core.api.types import ApiError

from ..messages import msg
from ..repo import history, local, merging, message, refs, reliance
from ..types import SquashIn, SquashOut


def squash(i: SquashIn) -> ActionResult[SquashOut]:
    branch, base = i["branch"], i.get("base") or local.base_branch()
    ref = refs.parse("branch", branch)
    if branch in (base, local.known_base()) or ref["valid"] and ref["template"] != "branch-name":
        raise ApiError(msg("branch_protected", branch))
    if merging.begun():
        raise ApiError(msg("merge_open"))
    local.fetch()
    if i.get("base"):   # умолчание не заменяет базу, которую записал start
        local.note_base(branch, base)
    head, there = local.head_of(branch), local.remote(branch)
    onto = local.remote(base) or local.head_of(base)
    point = local.git("merge-base", onto, head)
    # Обрыв между push и сменой локальной ветки: готовый коммит создан от базы, и в истории ветки его нет.
    if there and not local.contains(head, there) and _sent(there, point, head, i):
        return _moved(branch, head, there, True)
    history.note_origin(branch, base)
    own = history.own(point, head)
    kept: ActionResult[SquashOut] = {"status": "success", "data": {"commit": head, "head": head}}
    behind = bool(there) and not local.contains(head, there)
    if not own and not behind or there and reliance.under_review(branch) or _has_parts(branch, onto, head, there):
        return kept
    if behind:
        raise ApiError(msg("branch_behind", branch) if there == local.pushed(branch) else msg("push_foreign", branch))
    if there and not i["push"] or local.shared(branch) or reliance.held(branch, own):
        return kept
    text = _text(i)
    made = head if len(own) == 1 and _message(head) == text else _joined(head, point, text)
    if i["push"] and made != there:
        local.replace(branch, there, made)
    return _moved(branch, head, made, i["push"])


def _sent(there: str, point: str, head: str, i: SquashIn) -> bool:
    """Tells whether origin already has the squash of a branch."""
    same = local.git("log", "-1", "--format=%T %P", there) == f"{local.git('rev-parse', f'{head}^{{tree}}')} {point}"
    # Сообщение между обрывом и повтором могли сменить. Одиночный коммит с тем же деревом бывает и правкой сообщения человеком.
    ours = len(history.own(point, head)) > 1 and i["branch"] in history.branches(point, there)
    return same and (ours or _message(there) == _text(i))


# Дерево то же, поэтому рабочая копия и правки в ней не меняются.
def _moved(branch: str, head: str, made: str, pushed: bool) -> ActionResult[SquashOut]:
    """Puts a branch on its squash."""
    if pushed:
        local.note_pushed(branch, made)
    if made != head:
        local.git("update-ref", "-m", "ah git.squash", f"refs/heads/{branch}", made, head)
    return {"status": "success", "data": {"commit": made, "head": made}}


# База сверяется текущая: на origin в ветку могли влить более свежую, чем в локальную.
def _has_parts(branch: str, onto: str, head: str, there: str) -> bool:
    """Tells whether a branch has commits of other tasks."""
    return any(history.branches(onto, tip) - {branch} for tip in (head, there) if tip)


def _text(i: SquashIn) -> str:
    return message.compose(i["message"], i["branch"], i.get("issue", ""))


def _message(commit: str) -> str:
    return local.git("log", "-1", "--format=%B", commit)


def _joined(head: str, point: str, text: str) -> str:
    """Makes one commit of the commits of a branch and leaves the branch as it is."""
    signed = ["-S"] if local.attempt("config", "--type=bool", "commit.gpgSign")[1].strip() == "true" else []
    return local.git("commit-tree", *signed, "-p", point, "-m", text, f"{head}^{{tree}}")
