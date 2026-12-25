"""Working copies of a task: ah git handoff, ah git take and git.cleanup."""

import json

import pytest

from tests.modules.git.conftest import BRANCH


@pytest.fixture
def apart(repo):
    """Task in its own working copy with one commit that origin has."""
    started = repo.done("start", issue="7", type="feat", summary="Notes", base="", worktree=True)
    tree = repo.root / started["tree"]
    (tree / "notes.txt").write_text("note\n", encoding="utf-8")
    repo.done("commit", cwd=tree, branch=BRANCH, issue="7", message={"type": "feat", "summary": "Add notes"})
    repo.done("push", cwd=tree, branch=BRANCH)
    return repo, tree


def merge(repo, base="main", squash=True):
    """Merges the branch into its base at origin the way the hosting does."""
    copy = repo.colleague
    repo.git_in(copy, "fetch", "-q", "origin")
    repo.git_in(copy, "checkout", "-q", "-B", base, f"origin/{base}")
    repo.git_in(copy, "merge", "-q", *(["--squash"] if squash else ["--no-ff", "--no-edit"]), f"origin/{BRANCH}")
    if squash:
        repo.git_in(copy, "commit", "-q", "-m", "feat: 7 Add notes (#12)")
    repo.git_in(copy, "push", "-q", "origin", base)


def test_handed_off_branch_is_free_and_is_taken_back(apart):
    repo, tree = apart
    handed = repo.ah("git", "handoff", BRANCH)
    assert handed.code == 0, handed.err
    back = json.loads(handed.out)["takeCommand"]
    assert back == f"ah git take {BRANCH}"
    repo.git("switch", "-q", BRANCH)
    repo.git("switch", "-q", "main")
    taken = repo.ah(*back.split()[1:])
    assert taken.code == 0, taken.err
    assert repo.root / json.loads(taken.out)["taskDir"] == tree.parent
    assert repo.here(tree) == BRANCH


def test_copy_with_edits_is_not_handed_off(apart):
    repo, tree = apart
    (tree / "notes.txt").write_text("edited\n", encoding="utf-8")
    assert repo.ah("git", "handoff", BRANCH).code != 0
    assert (repo.here(tree), (tree / "notes.txt").read_text(encoding="utf-8")) == (BRANCH, "edited\n")
    repo.git_in(tree, "checkout", "-q", "notes.txt")
    assert repo.ah("git", "handoff", BRANCH).code == 0


@pytest.mark.parametrize("squash", [True, False])
def test_merged_task_is_removed_and_a_repeat_succeeds(apart, squash):
    repo, tree = apart
    merge(repo, squash=squash)
    repo.pushed_by_colleague("main", "notes.txt", "changed later\n")
    assert repo.done("cleanup", merged=[BRANCH]) == {"removed": [BRANCH], "kept": []}
    assert not tree.exists() and not repo.git("branch", "--list", BRANCH)
    assert repo.done("cleanup", merged=[BRANCH])["kept"] == []


def test_part_merged_into_the_branch_of_its_parent_is_removed(repo):
    repo.git("branch", "feature/1-parent")
    repo.done("start", issue="7", type="feat", summary="Notes", base="feature/1-parent", worktree=False)
    repo.work()
    repo.done("push", branch=BRANCH)
    merge(repo, "feature/1-parent")
    assert repo.done("cleanup", merged=[BRANCH])["removed"] == [BRANCH]


def test_main_clone_leaves_only_the_removed_branch(repo):
    repo.done("start", issue="7", type="feat", summary="Notes", base="", worktree=False)
    repo.work()
    repo.done("push", branch=BRANCH)
    merge(repo)
    repo.git("switch", "-qc", "own")
    assert repo.done("cleanup", merged=["feature/9-none"]) and repo.here() == "own"
    repo.git("switch", "-q", BRANCH)
    repo.git("branch", "-qD", "own")
    assert repo.done("cleanup", merged=[BRANCH])["removed"] == [BRANCH]
    assert repo.here() == "main"


def test_head_that_the_base_does_not_hold_is_kept(apart):
    repo, tree = apart
    merge(repo)
    (tree / "later.txt").write_text("not in the PR\n", encoding="utf-8")
    repo.done("commit", cwd=tree, branch=BRANCH, message={"type": "feat", "summary": "Later"})
    assert repo.done("cleanup", merged=[BRANCH]) == {"removed": [], "kept": [BRANCH]}
    assert (tree / "later.txt").is_file()


def test_copy_of_a_person_is_left(repo):
    copy = repo.root.parent / "own-copy"
    repo.done("start", issue="7", type="feat", summary="Notes", base="", worktree=False)
    repo.work()
    repo.done("push", branch=BRANCH)
    merge(repo)
    repo.git("switch", "-q", "main")
    repo.git("worktree", "add", "-q", str(copy), BRANCH)
    assert BRANCH not in repo.done("cleanup", merged=[BRANCH])["removed"]
    assert repo.here(copy) == BRANCH
