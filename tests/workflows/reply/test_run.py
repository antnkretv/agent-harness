"""Runs of the reply workflow on stubs of the modules."""

import json
from typing import Any, ClassVar

import pytest

from tests.conftest import Project
from tests.workflows.conftest import WorkflowProject

MENTION = {"id": "c1", "author": "ann", "body": "@fake why a list?"}
COMMENTED = {"id": "1", "url": "https://x/1"}
CHANGE = {"number": 12, "url": "https://x/12", "state": "open", "draft": False, "labels": [], "base": "main", "head": "feature/7-notes",
          "headSha": "", "files": ["notes.py"], "body": "", "comments": [], "reviews": [], "threads": []}
ISSUE = {"key": "7", "url": "https://x/issues/7", "title": "Notes", "body": "Keep notes", "status": "open", "labels": [], "assignees": [],
         "comments": [{**MENTION, "fromHuman": True}]}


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
    found.config({"tracker": found.connect("tracker", {"comment": COMMENTED, "get-issue": ISSUE})})
    found.commit("modules")
    found.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "headSha": found.git("rev-parse", "HEAD").strip()}})
    found.git("update-ref", "refs/remotes/origin/main", "HEAD")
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
    assert comment["slots"] == {"answer": "It is a test"}
    assert mentioned.events("engine/run.finished")


def test_answer_to_a_change_sees_the_mention_and_the_diff(mentioned):
    head = mentioned.proposed("notes.py", "NOTES = []\n")
    mentioned.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "headSha": head, "comments": [MENTION]}})
    mentioned.tell("run", "reply", "--comment", "c1", "--change", "12")
    assert MENTION["body"] in mentioned.said.out and "+NOTES = []" in mentioned.said.out


def test_answer_waits_for_a_human_when_the_diff_does_not_come_twice(mentioned):
    mentioned.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, "headSha": "f" * 40}})
    mentioned.tell("run", "reply", "--comment", "c1", "--change", "12", code=3)
    assert len(mentioned.events("engine/step.retried")) == len(mentioned.events("engine/run.blocked")) == 1
    said = {"agent": "fake", "session": "s1", "event": "prompt.submit", "prompt": "ah workflow resume", "human": True}
    mentioned.ah("agents", "hook", "fake", "prompt.submit", input=json.dumps(said))
    mentioned.log = []
    assert mentioned.events("engine/run.unblocked")
    assert len(mentioned.events("engine/run.blocked")) == 1   # дифф снимет следующая команда агента


def test_answer_to_an_issue_sees_its_text_and_the_mention(mentioned):
    mentioned.tell("run", "reply", "--comment", "c1", "--issue", "7")
    [answer] = mentioned.given("answer")
    assert (answer["target"]["body"], answer["target"]["comments"]) == ("Keep notes", ISSUE["comments"])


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
    mentioned.write("other.py", "NOTES = []\n")
    mentioned.refused("answer", "reply.answer/answer-text", "other.py")
    (mentioned.root / "other.py").unlink()
    mentioned.work("answer")
