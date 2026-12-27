"""Runs of the reply workflow on stubs of the modules."""

from typing import Any, ClassVar

import pytest

from tests.conftest import Project
from tests.workflows.conftest import WorkflowProject

COMMENTED = {"id": "1", "url": "https://x/1"}


class ReplyProject(WorkflowProject):
    """Project whose reply runs answer a mention."""

    REPORTS: ClassVar[dict[str, dict[str, Any]]] = {
        "answer": {"data": {"answer": "It is a test", "evidence": [{"kind": "read", "path": "README.md"}]}}}


@pytest.fixture
def mentioned(project: Project) -> ReplyProject:
    """Project with a mention of the agent in a comment."""
    found = ReplyProject(project.root, project.machine)
    found.stub_gates("git", "agents")
    found.hosting({"comment": COMMENTED})
    found.config({"tracker": found.connect("tracker", {"comment": COMMENTED})})
    found.commit("modules")
    return found


@pytest.mark.parametrize("args, action, where", [
    (("--change", "12"), "git.comment", {"number": 12}),
    (("--issue", "7"), "tracker.comment", {"key": "7"}),
], ids=["change", "issue"])
def test_answer_goes_where_the_mention_is(mentioned, args, action, where):
    mentioned.tell("run", "reply", "--comment", "c1", *args)
    mentioned.work("answer")
    assert mentioned.went("git.comment", "tracker.comment") == [action]
    [comment] = mentioned.given(action)
    assert comment.items() >= where.items()
    assert comment["slots"]["answer"] == "It is a test"
    assert mentioned.events("engine/run.finished")


@pytest.mark.parametrize("word, fields", [
    ("answer", {"answer": " "}),
    ("evidence", {"evidence": []}),
    ("no-such.md", {"evidence": [{"kind": "read", "path": "no-such.md"}]}),
], ids=["no answer", "no evidence", "no file"])
def test_answer_stands_on_evidence(mentioned, word, fields):
    mentioned.tell("run", "reply", "--comment", "c1", "--change", "12")
    mentioned.refused("answer", "reply.answer/answer-text", word, **fields)


def test_answer_changes_no_files(mentioned):
    mentioned.write("draft.md", "Left by a human\n")
    mentioned.tell("run", "reply", "--comment", "c1", "--change", "12")
    mentioned.write("notes.py", "NOTES = []\n")
    mentioned.refused("answer", "reply.answer/answer-text", "notes.py")
    (mentioned.root / "notes.py").unlink()
    mentioned.work("answer")
