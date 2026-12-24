"""Working copy a run goes in: the one its branch stands in."""

import os
from pathlib import Path

from core.config.project import Project
from core.context.git import git
from core.lib.refusal import INVALID, Refusal

from ..journal.log import own_directory
from ..messages import msg


# Нет ветки - пустая строка.
def branch_of(workdir: Path) -> str:
    """Returns the branch that stands in a working copy."""
    return (git(workdir, "symbolic-ref", "--quiet", "--short", "HEAD") or "").strip()


def head_of(workdir: Path) -> str:
    """Returns the commit of a working copy."""
    return (git(workdir, "rev-parse", "HEAD") or "").strip()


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


# Новую копию называет строка для человека. Без ветки запуск идет там, откуда его зовут. settled=False - запуск свою ветку еще не
# записал: ветку, с которой он начат, мог сменить в клоне его же оборванный шаг, поэтому копию для нее не заводят.
def enter(project: Project, branch: str, run: str, *, settled: bool = True) -> str | None:
    """Makes the working copy of the branch of a run the current directory and tells when it had to be made."""
    if not branch or branch_of(project.workdir) == branch:
        os.chdir(project.workdir)
        return None
    if found := copy_of(project, branch):
        os.chdir(found)
        return None
    if not settled:
        os.chdir(project.workdir)
        return None
    tree = task_directory(project, branch) / "tree"
    if not any(git(project.root, "rev-parse", "--verify", "--quiet", ref)
               for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}")):
        raise Refusal(INVALID, msg("branch_none", branch, run))
    own_directory(project.ah / "worktrees")
    git(project.root, "worktree", "prune")
    if git(project.root, "worktree", "add", str(tree), branch) is None:
        raise Refusal(INVALID, msg("worktree_failed", branch, tree))
    os.chdir(tree)
    return msg("worktree_added", branch, tree)
