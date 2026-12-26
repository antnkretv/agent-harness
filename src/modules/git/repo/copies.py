"""Working copies of tasks."""

from pathlib import Path

from core.api.types import ApiError

from . import local


# Путь от основного клона, как его называет движок.
def directory(branch: str) -> str:
    """Returns the directory of a task."""
    return f".ah/worktrees/{branch}/"


def tree(branch: str) -> Path:
    """Returns the separate working copy of a task."""
    return (local.main_clone() / directory(branch) / "tree").resolve()


def put_apart(branch: str) -> None:
    """Puts a branch that stands nowhere into the separate working copy of its task."""
    path = tree(branch)
    if path in local.copies():
        local.require_clean(path)
        local.git("switch", "--quiet", branch, cwd=path)
        return
    ignored = local.main_clone() / ".ah" / "worktrees" / ".gitignore"
    ignored.parent.mkdir(parents=True, exist_ok=True)
    ignored.write_text("*\n", encoding="utf-8")
    local.git("worktree", "prune")
    try:
        local.git("worktree", "add", "--quiet", str(path), branch)
    except ApiError:   # отказ git за собой убирает сам, а путь мог быть занят и до него
        raise
    except BaseException:
        local.attempt("worktree", "remove", "--force", "--force", str(path))
        raise
