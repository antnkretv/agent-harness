"""Commits of a branch."""

from . import local, message
from .local import attempt, contains, git


def own(base: str, head: str) -> list[str]:
    """Returns the commits of a head that a base does not have, the last one first."""
    return git("rev-list", f"{base}..{head}").split()


def texts(head: str, *known: str) -> list[tuple[str, str]]:
    """Returns the commits of a head that known ones do not have, without merges, each with its message."""
    records = git("log", "--no-merges", "--format=%H%x00%B%x1e", head, "--not", *filter(None, known)).split("\x1e")
    return [(sha, text.strip()) for sha, _, text in (record.strip().partition("\0") for record in records) if sha]


def branches(base: str, head: str) -> set[str]:
    """Returns the task branches the commits of a head name."""
    start = message.branch_line()
    return {name for _, text in texts(head, base) for name in message.branches(text, start)}


# Имя ветки в сообщении видно из любого клона, а ссылки refs/ah/ есть только в своем.
def note_origin(branch: str, base: str) -> bool:
    """Remembers whose commits origin has got in a branch and tells whether that is known."""
    there, known, onto = local.remote(branch), local.pushed(branch), local.remote(base) or local.local(base)
    if there in ("", known):
        return True
    if not onto:   # без базы ее коммиты сошли бы за чужие
        return False
    start = message.branch_line()
    if any(branch not in message.branches(text, start) for _, text in texts(there, known, onto)):
        local.note_shared(branch, there)
    elif contains(local.head_of(branch), there):
        local.note_pushed(branch, there)
    return True


# Влитый squash узнают по дереву: слияние головы с коммитом базы ничего в нем не меняет. База могла уйти дальше и
# переписать те же строки, поэтому сверяется каждый ее коммит.
def kept_in(base: str, head: str) -> bool:
    """Tells whether a base has all the changes of a head."""
    if contains(base, head):
        return True
    point = attempt("merge-base", base, head)[1].strip()
    commits = git("rev-list", "--reverse", "--first-parent", "--no-commit-header", "--format=%H %T", f"{point}..{base}")
    return any(_holds(sha, tree, head) for sha, tree in map(str.split, commits.splitlines()))


# Человек мог добавить свой коммит, поэтому хватает одного коммита комплекта. Другую ветку задачи называют влитые дочерние PR.
def foreign(base: str, head: str, branch: str) -> bool:
    """Tells whether no commit of a head names a task branch."""
    return message.branch_line() is not None and not any(message.of_task(name, branch) for name in branches(base, head))


def _holds(sha: str, tree: str, head: str) -> bool:
    ok, output = attempt("merge-tree", "--write-tree", sha, head)
    return ok and output.split()[0] == tree
