"""git.sync-base, git.push and git.head: a branch, its copy at origin and its base."""

from tests.modules.git.conftest import BRANCH, COMMIT


def test_sync_brings_commits_of_the_branch_from_origin_and_of_the_base(task):
    task.work()
    task.done("push", branch=BRANCH)
    task.pushed_by_colleague(BRANCH, "part.txt")
    task.pushed_by_colleague("main", "base.txt")
    task.write("README.md", "edited\n")
    synced = task.done("sync-base", branch=BRANCH, base="main")
    assert synced == {"head": task.sha(), "conflicts": []}
    assert all((task.root / name).is_file() for name in ("notes.txt", "part.txt", "base.txt"))
    assert (task.root / "README.md").read_text(encoding="utf-8") == "edited\n"
    assert task.done("sync-base", branch=BRANCH, base="main") == synced


def test_conflict_is_listed_until_the_next_commit_ends_the_merge(task):
    task.work("same.txt", "ours\n")
    base = task.pushed_by_colleague("main", "same.txt")
    synced = task.done("sync-base", branch=BRANCH, base="main")
    assert synced["conflicts"] == ["same.txt"]
    assert task.done("sync-base", branch=BRANCH, base="main") == synced
    task.write("same.txt", "both\n")
    task.done("commit", branch=BRANCH, message=COMMIT)
    assert base in task.git("log", "-1", "--format=%P").split()
    assert task.done("sync-base", branch=BRANCH, base="main") == {"head": task.sha(), "conflicts": []}


def test_sync_that_would_touch_edits_leaves_them_and_merges_nothing(task):
    task.pushed_by_colleague("main", "README.md")
    task.write("README.md", "edited\n")
    before = task.sha()
    assert task.done("sync-base", branch=BRANCH, base="main") == {"head": before, "conflicts": []}
    assert (task.root / "README.md").read_text(encoding="utf-8") == "edited\n"


def test_sync_brings_a_file_whose_line_ends_alone_differ(task):
    base = task.pushed_by_colleague("main", "README.md")
    task.other_line_ends("README.md")
    assert task.done("sync-base", branch=BRANCH, base="main") == {"head": base, "conflicts": []}


def test_push_takes_commits_of_origin_and_repeats_with_the_same_head(task):
    task.work()
    task.done("push", branch=BRANCH)
    theirs = task.pushed_by_colleague(BRANCH, "part.txt")
    task.work("more.txt")
    pushed = task.done("push", branch=BRANCH)
    assert pushed == {"head": task.sha()} == {"head": task.at_origin(BRANCH)} == task.done("head", branch=BRANCH)
    assert theirs in task.git("rev-list", BRANCH).split()
    assert task.done("push", branch=BRANCH) == pushed


def test_push_that_cannot_be_merged_with_origin_is_refused_without_force(task):
    task.work("same.txt", "first\n")
    task.done("push", branch=BRANCH)
    theirs = task.pushed_by_colleague(BRANCH, "same.txt")
    own = task.work("same.txt", "ours\n")
    assert task.refuses("push", branch=BRANCH)
    assert (task.at_origin(BRANCH), task.sha()) == (theirs, own)
    assert not task.git("status", "--porcelain")
