"""Working copy a run goes in: the one its branch stands in."""

import os
from pathlib import Path

from core.config.project import Project
from core.context.git import git
from core.lib.refusal import INVALID, Refusal

from ..journal.log import own_directory
from ..messages import msg


# Коммит, на который enter поставил копию без ветки. Ссылка своя у каждой копии.
_PLACED = "refs/worktree/ah"


# Нет ветки - пустая строка. Копию без ветки, которую завел enter, называет ее каталог.
def branch_of(workdir: Path) -> str:
    """Returns the branch a working copy is for."""
    place, _, name = workdir.as_posix().removesuffix("/tree").rpartition("/.ah/worktrees/")
    return _standing(workdir) or (name if place and workdir.name == "tree" else "")


def head_of(workdir: Path) -> str:
    """Returns the commit of a working copy."""
    return (git(workdir, "rev-parse", "HEAD") or "").strip()


def _standing(workdir: Path) -> str:
    """Returns the branch that stands in a working copy."""
    return (git(workdir, "symbolic-ref", "--quiet", "--short", "HEAD") or "").strip()


def task_directory(project: Project, branch: str) -> Path:
    """Returns the directory of a task."""
    return project.ah / "worktrees" / branch


def copy_of(project: Project, branch: str) -> Path | None:
    """Returns the working copy a branch stands in."""
    path = None
    for line in (git(project.root, "worktree", "list", "--porcelain") or "").splitlines():
        name, _, value = line.partition(" ")
        if name == "worktree":
            path = Path(value)
        elif name == "branch" and value == f"refs/heads/{branch}" and path is not None and path.is_dir():
            return path
    return None


# Новую копию называет строка для человека. Без ветки запуск идет там, откуда его зовут. stays - ветку сменил в клоне оборванный шаг
# самого запуска, и копию для прежней не заводят. own - ветка создана запуском; чужую, например develop, копия не занимает.
def enter(project: Project, branch: str, run: str, *, stays: bool = False, own: bool = True) -> str | None:
    """Makes the working copy of the branch of a run the current directory and tells when it had to be made."""
    if not branch or _standing(project.workdir) == branch:
        os.chdir(project.workdir)
        return None
    if found := copy_of(project, branch):
        os.chdir(found)
        return None
    if stays:
        os.chdir(project.workdir)
        return None
    tree = task_directory(project, branch) / "tree"
    ref = next((ref for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}")
                if git(project.root, "rev-parse", "--verify", "--quiet", ref)), None)
    if ref is None:
        raise Refusal(INVALID, msg("branch_none", branch, run))
    own_directory(project.ah / "worktrees")
    git(project.root, "worktree", "prune")
    if (tree / ".git").is_file() and not _standing(tree):
        # Свои коммиты копии переход потерял бы. Мешают правки - git сам отказывает.
        moved = ((head_of(tree) == _commit(tree, _PLACED) or git(tree, "merge-base", "--is-ancestor", "HEAD", ref) is not None)
                 and git(tree, "switch", *([branch] if own else ["--detach", ref])) is not None)
        if moved or not own:
            os.chdir(tree)
            if moved:
                git(tree, "update-ref", _PLACED, "HEAD")
            return None if head_of(tree) == _commit(tree, ref) else msg("worktree_kept", tree, branch)
    if git(project.root, "worktree", "add", *([str(tree), branch] if own else ["--detach", str(tree), ref])) is None:
        raise Refusal(INVALID, msg("worktree_failed", branch, tree))
    git(tree, "update-ref", _PLACED, "HEAD")
    os.chdir(tree)
    return msg("worktree_added", branch, tree)


def _commit(workdir: Path, ref: str) -> str:
    return (git(workdir, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") or "").strip()
