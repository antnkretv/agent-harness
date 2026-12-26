"""Merges into a working copy."""

from pathlib import Path

from core.api.types import ApiError

from ..messages import msg
from .local import attempt, commit, contains, edited, git, names


def begun(cwd: Path | None = None) -> bool:
    """Tells whether a merge waits for its commit."""
    return bool(commit("MERGE_HEAD", cwd))


def conflicts(cwd: Path | None = None) -> list[str]:
    """Returns files with a conflict."""
    return names("diff", "--name-only", "--diff-filter=U", "-z", cwd=cwd)


def merge(ref: str, cwd: Path | None = None) -> list[str]:
    """Merges a commit unless it touches uncommitted changes and returns files with a conflict."""
    if begun(cwd):   # начатое слияние заканчивает тот, кто его начал
        return conflicts(cwd)
    before, clean = git("rev-parse", "HEAD", cwd=cwd), not edited(cwd)
    if contains(before, ref):
        return []
    try:
        ok, output = attempt("merge", "--quiet", "--no-edit", "--ff", "--no-autostash", ref, cwd=cwd)
    except BaseException:
        # Оборванное слияние оставляет часть файлов ref вне индекса: первый сброс берет их под учет, второй убирает.
        if clean:
            git("reset", "--quiet", "--hard", ref, cwd=cwd)
            git("reset", "--quiet", "--hard", before, cwd=cwd)
        raise
    found = conflicts(cwd)
    if ok or found:
        return found
    if begun(cwd):   # слияние остановил хук проекта
        git("merge", "--abort", cwd=cwd)
    elif not clean:
        return []
    raise ApiError(msg("git_refused", "merge", output.strip()))
