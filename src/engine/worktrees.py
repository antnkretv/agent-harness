"""Directory .ah/worktrees/ with the state of runs."""

from pathlib import Path


def directory(ah: Path) -> Path:
    """Returns the directory; its own .gitignore keeps the state of runs out of git."""
    found = ah / "worktrees"
    found.mkdir(parents=True, exist_ok=True)
    ignore = found / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return found
