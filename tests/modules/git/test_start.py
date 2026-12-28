"""git.start: the branch of a task and its working copy."""

import pytest

from tests.modules.git.conftest import BRANCH, START


@pytest.mark.parametrize("given, branch", [
    ({"issue": "7", "type": "fix", "issueType": "Feature", "summary": "Add notes"}, "bugfix/7-add-notes"),
    ({"issue": "PROJ-7", "issueType": "Feature", "summary": "Добавить заметки"}, "feature/proj-7-dobavit-zametki"),
    ({"issueType": "Unknown", "summary": "Notes"}, "chore/notes"),
    ({"type": "docs", "summary": "Notes"}, "chore/notes"),
])
def test_branch_is_named_by_the_task_and_starts_at_the_base(repo, given, branch):
    started = repo.done("start", **given, base="", worktree=False)
    assert (started["branch"], started["base"]) == (branch, "main")
    assert started["taskDir"].rstrip("/").endswith(f".ah/worktrees/{branch}")
    assert (repo.here(), repo.sha()) == (branch, repo.at_origin("main"))


def test_repeat_takes_the_branch_of_the_issue_and_moves_it_only_without_own_commits(repo):
    assert repo.start()["branch"] == BRANCH
    base = repo.pushed_by_colleague("main", "theirs.txt")
    repo.start()
    assert repo.sha() == base
    own = repo.work()
    repo.pushed_by_colleague("main", "more.txt")
    assert repo.start(summary="Renamed issue", type="fix")["branch"] == BRANCH
    assert repo.sha() == own


def test_worktree_leaves_the_main_clone_on_the_base(repo):
    started = repo.start(worktree=True)
    tree = repo.root / started["tree"]
    assert (repo.here(tree), repo.here()) == (BRANCH, "main")
    assert not repo.git("status", "--porcelain")
    assert repo.start(worktree=True) == started


# Так файл выглядит в Windows после ah sync: размер другой, а содержимое для git то же.
def test_line_ends_alone_are_not_an_edit(repo):
    repo.git("config", "core.autocrlf", "true")
    text = (repo.root / "README.md").read_bytes()
    (repo.root / "README.md").unlink()
    repo.git("checkout", "-q", "README.md")
    (repo.root / "README.md").write_bytes(text)
    assert repo.git("status", "--porcelain")
    repo.start()
    assert repo.start(worktree=True)["tree"]


def test_worktree_takes_the_branch_that_exists(repo):
    repo.start()
    own = repo.work()
    tree = repo.root / repo.start(worktree=True)["tree"]
    assert (repo.here(tree), repo.git_in(tree, "rev-parse", "HEAD"), repo.here()) == (BRANCH, own, "main")


def test_base_that_origin_lacks_is_pushed(repo):
    repo.git("branch", "feature/1-parent")
    assert repo.start(base="feature/1-parent")["base"] == "feature/1-parent"
    assert repo.at_origin("feature/1-parent") == repo.sha("feature/1-parent")


def test_branch_pushed_from_another_machine_is_found(repo):
    repo.start()
    own = repo.work()
    repo.done("push", branch=BRANCH)
    repo.git("switch", "-q", "main")
    repo.git("branch", "-qD", BRANCH)
    repo.start(summary="Renamed issue")
    assert (repo.here(), repo.sha()) == (BRANCH, own)


def test_branch_of_another_author_is_refused(repo):
    repo.git("switch", "-qc", BRANCH)
    repo.write("own.txt", "own\n")
    repo.commit("Own work")
    repo.git("switch", "-q", "main")
    assert repo.refuses("start", **START)
    assert (repo.here(), repo.titles()) == ("main", ["Own work"])
    assert repo.start(issue="8")["branch"] == "feature/8-notes"
