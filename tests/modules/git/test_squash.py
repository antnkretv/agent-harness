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
    assert (two.titles(), two.sha("HEAD^"), two.sha("HEAD^{tree}")) == (["feat: #7 Add notes in one commit"], base, tree)
    assert f"Task-Branch: {BRANCH}" in two.git("log", "-1", "--format=%B")
    assert two.at_origin(BRANCH) == two.sha()
    assert squash(two) == done


def test_squash_without_push_leaves_origin(task):
    task.work()
    task.work("more.txt")
    squash(task, push=False)
    assert (len(task.titles()), task.at_origin(BRANCH)) == (1, "")


def test_history_at_origin_is_replaced_before_the_branch(two):
    head = two.sha()
    assert squash(two, push=False) == {"commit": head, "head": head}
    hook = two.root.parent / "origin.git/hooks/pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    assert two.refuses("squash", branch=BRANCH, issue="7", base="main", message=SQUASH, push=True)
    assert (two.sha(), two.at_origin(BRANCH)) == (head, head)
    hook.unlink()
    done = squash(two)
    two.git("reset", "-q", "--soft", head)   # обрыв между push и сменой ветки
    assert squash(two) == done == {"commit": two.sha(), "head": two.at_origin(BRANCH)}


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


def test_history_of_an_open_pull_request_stays(two):
    two.reply("git.fake", "get-change", {"status": "success", "data": {
        "number": 12, "url": "https://x/12", "state": "open", "draft": True, "labels": [], "base": "main", "head": BRANCH,
        "headSha": two.sha(), "files": [], "body": "", "comments": [], "reviews": [], "threads": []}})
    head = two.sha()
    assert squash(two) == {"commit": head, "head": head}
    assert (two.sha(), two.at_origin(BRANCH)) == (head, head)


@pytest.mark.parametrize("branch", ["main", "release/1.2.0"])
def test_base_and_release_branches_are_not_squashed(two, branch):
    two.git("switch", "-qC", branch)
    before = two.sha()
    assert two.refuses("squash", branch=branch, base="main", message=SQUASH, push=False)
    assert two.sha(branch) == before
    two.git("switch", "-q", BRANCH)
    two.git("branch", "-qf", branch, "origin/main")
    assert squash(two)["head"] != before
