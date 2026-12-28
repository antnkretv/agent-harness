"""git.commit: one commit of the working copy by the templates of the module."""

import pytest

from tests.modules.git.conftest import BRANCH, COMMIT

EMPTY = {"type": "", "scope": "", "breaking": "", "summary": "", "body": ""}


def test_commit_takes_the_whole_diff_and_the_templates(task):
    task.write("notes.txt", "note\n")
    (task.root / "README.md").unlink()
    done = task.done("commit", branch=BRANCH, issue="7", message={**COMMIT, "scope": "api", "body": "Notes are kept."})
    assert done == {"commit": task.sha(), "title": "feat(api): #7 Add notes", "files": ["README.md", "notes.txt"]}
    assert task.git("log", "-1", "--format=%B").strip() == \
        f"feat(api): #7 Add notes\n\nNotes are kept.\n\nTask-Branch: {BRANCH}\nIssue: 7"
    assert not task.git("status", "--porcelain")


def test_repeat_without_a_diff_makes_no_commit(task):
    own = task.work()
    assert task.done("commit", branch=BRANCH, issue="7", message=COMMIT)["commit"] == ""
    assert (task.sha(), task.titles()) == (own, ["feat: #7 Add notes"])


@pytest.mark.parametrize("given", [{}, {"message": {}}, {"message": EMPTY}])
def test_fields_are_needed_only_for_a_commit(task, given):
    before = task.sha()
    assert task.done("commit", branch=BRANCH, **given) == {"commit": "", "title": "", "files": []}
    task.write("notes.txt", "note\n")
    assert task.refuses("commit", branch=BRANCH, **given)
    assert task.sha() == before


def test_message_without_an_issue_and_a_body_has_no_empty_parts(task):
    task.write("notes.txt", "note\n")
    task.done("commit", branch=BRANCH, message=COMMIT)
    assert task.git("log", "-1", "--format=%B").strip() == f"feat: Add notes\n\nTask-Branch: {BRANCH}"


def test_setting_names_the_template_file(task):
    task.write("commit.md", "${Title}\n\nFrom: ${Branch}\n")
    task.config({"git": {"commit-message": "commit.md"}})
    task.done("commit", branch=BRANCH, message=COMMIT)
    assert task.git("log", "-1", "--format=%B").strip() == f"feat: Add notes\n\nFrom: {BRANCH}"


def test_commit_outside_the_branch_of_the_task_is_refused(task):
    task.write("notes.txt", "note\n")
    task.git("switch", "-q", "main")
    before = task.sha()
    assert task.refuses("commit", branch=BRANCH, message=COMMIT)
    assert task.sha() == before
    task.git("switch", "-q", BRANCH)
    assert task.done("commit", branch=BRANCH, message=COMMIT)["files"] == ["notes.txt"]


@pytest.mark.parametrize("fields", [{"type": "feature"}, {"summary": "n" * 80}, {"body": "word " * 101}])
def test_message_outside_the_settings_is_refused(task, fields):
    task.write("notes.txt", "note\n")
    assert task.refuses("commit", branch=BRANCH, message={**COMMIT, **fields})
    assert not task.titles()
    assert task.done("commit", branch=BRANCH, message=COMMIT)["commit"] == task.sha()
