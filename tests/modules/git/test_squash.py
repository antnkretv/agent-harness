"""git.squash: one commit of the branch unless someone else relies on its history."""

import pytest

from tests.modules.git.conftest import BRANCH

SQUASH = {"type": "feat", "summary": "Add notes in one commit"}


def squash(repo, push=True, branch=BRANCH):
    return repo.done("squash", branch=branch, issue="7", base="main", message=SQUASH, push=push)


@pytest.fixture
def two(task):
    """Branch with two commits of the kit that origin has."""
    task.work()
    task.work("more.txt")
    task.done("push", branch=BRANCH)
    return task


def test_squash_leaves_one_commit_on_the_base_and_repeats_nothing(two):
    base = two.pushed_by_colleague("main", "base.txt")
    two.done("sync-base", branch=BRANCH, base="main")
    tree = two.sha("HEAD^{tree}")
    done = squash(two)
    assert done == {"commit": two.sha(), "head": two.sha()}
    assert (two.titles(), two.sha("HEAD^"), two.sha("HEAD^{tree}")) == (["feat: 7 Add notes in one commit"], base, tree)
    assert f"Task-Branch: {BRANCH}" in two.git("log", "-1", "--format=%B")
    assert two.at_origin(BRANCH) == two.sha()
    assert squash(two) == done


def test_squash_without_push_leaves_origin(task):
    task.work()
    task.work("more.txt")
    squash(task, push=False)
    assert (len(task.titles()), task.at_origin(BRANCH)) == (1, "")


def test_squash_cut_before_its_push_only_pushes(two):
    head = squash(two, push=False)["head"]
    assert squash(two) == {"commit": head, "head": head}
    assert two.at_origin(BRANCH) == head


def test_push_of_someone_else_is_not_overwritten(two):
    own, theirs = two.sha(), two.pushed_by_colleague(BRANCH, "theirs.txt")
    assert two.refuses("squash", branch=BRANCH, base="main", message=SQUASH, push=True)
    assert (two.sha(), two.at_origin(BRANCH)) == (own, theirs)


@pytest.mark.parametrize("merged", ["another branch", "pull request"])
def test_history_that_others_rely_on_stays(two, merged):
    if merged == "another branch":
        two.git("branch", "feature/8-part", "HEAD^")
    else:
        two.pushed_by_colleague(BRANCH, "part.txt", message="feat: 8 Part\n\nTask-Branch: feature/8-part\nIssue: 8")
        two.done("sync-base", branch=BRANCH, base="main")
    head, there = two.sha(), two.at_origin(BRANCH)
    assert squash(two) == {"commit": head, "head": head}
    assert (two.sha(), two.at_origin(BRANCH)) == (head, there)


@pytest.mark.parametrize("branch", ["main", "release/1.2.0"])
def test_base_and_release_branches_are_not_squashed(two, branch):
    two.git("switch", "-qC", branch)
    before = two.sha()
    assert two.refuses("squash", branch=branch, base="main", message=SQUASH, push=False)
    assert two.sha(branch) == before
    two.git("switch", "-q", BRANCH)
    if branch != "main":
        two.git("branch", "-qD", branch)
    else:
        two.git("branch", "-qf", "main", "origin/main")
    assert squash(two)["head"] != before
