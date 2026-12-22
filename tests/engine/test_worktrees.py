"""Directory .ah/worktrees/."""

from engine import worktrees


def test_state_of_runs_stays_out_of_git(project):
    state = worktrees.directory(project.root / ".ah") / "task" / "run.db"
    state.parent.mkdir()
    state.write_text("x", encoding="utf-8")
    worktrees.directory(project.root / ".ah")
    assert state.exists()
    assert project.git("status", "--porcelain") == ""
