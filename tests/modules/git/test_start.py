"""git.start: the branch of a task and its working copy."""

import pytest

from tests.modules.git.conftest import BRANCH


def start(repo, **given):
    return repo.done("start", **{"issue": "7", "type": "feat", "summary": "Notes", "base": "", "worktree": False, **given})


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
    assert start(repo)["branch"] == BRANCH
    base = repo.pushed_by_colleague("main", "theirs.txt")
    start(repo)
    assert repo.sha() == base
    own = repo.work()
    repo.pushed_by_colleague("main", "more.txt")
    assert start(repo, summary="Renamed issue", type="fix")["branch"] == BRANCH
    assert repo.sha() == own


def test_worktree_leaves_the_main_clone_on_the_base(repo):
    started = start(repo, worktree=True)
    tree = repo.root / started["tree"]
    assert (repo.here(tree), repo.here()) == (BRANCH, "main")
    assert not repo.git("status", "--porcelain")
    assert start(repo, worktree=True) == started


def test_worktree_takes_the_branch_that_exists(repo):
    start(repo)
    own = repo.work()
    tree = repo.root / start(repo, worktree=True)["tree"]
    assert (repo.here(tree), repo.git_in(tree, "rev-parse", "HEAD"), repo.here()) == (BRANCH, own, "main")


def test_base_that_origin_lacks_is_pushed(repo):
    repo.git("branch", "feature/1-parent")
    assert start(repo, base="feature/1-parent")["base"] == "feature/1-parent"
    assert repo.at_origin("feature/1-parent") == repo.sha("feature/1-parent")


def test_branch_pushed_from_another_machine_is_found(repo):
    start(repo)
    own = repo.work()
    repo.done("push", branch=BRANCH)
    repo.git("switch", "-q", "main")
    repo.git("branch", "-qD", BRANCH)
    start(repo, summary="Renamed issue")
    assert (repo.here(), repo.sha()) == (BRANCH, own)


def test_branch_of_another_author_is_refused(repo):
    repo.git("switch", "-qc", BRANCH)
    repo.write("own.txt", "own\n")
    repo.commit("Own work")
    repo.git("switch", "-q", "main")
    assert repo.refuses("start", issue="7", type="feat", summary="Notes", base="", worktree=False)
    assert (repo.here(), repo.titles()) == ("main", ["Own work"])
    assert start(repo, issue="8")["branch"] == "feature/8-notes"
