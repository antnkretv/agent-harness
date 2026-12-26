"""Hook rules of issue-dev through ah agents hook with the fake agent."""

import json

import pytest


def edited(issue, path):
    """Decision on an edit of a file, nothing when the rules are silent."""
    event = {"agent": "fake", "session": "s1", "event": "tool.before", "tool": "edit", "input": {"path": str(path)}}
    result = issue.ah("agents", "hook", "fake", "tool.before", input=json.dumps(event))
    assert result.code == 0, result.err
    return json.loads(result.out)["decision"] if result.out.strip() else None


def lead(issue, *args):
    """Starts a run the session s1 leads."""
    issue.tell("run", "issue-dev", "--issue", "7", *args)
    event = {"agent": "fake", "session": "s1", "event": "tool.after", "tool": "Shell", "input": {"command": "ah workflow run issue-dev"},
             "exitCode": 0, "output": issue.said.out}
    issue.ah("agents", "hook", "fake", "tool.after", input=json.dumps(event))
    assert issue.data("engine/session.bound")


@pytest.mark.parametrize("args, before", [((), "plan"), (("--skip", "plan"), "requirements")], ids=["plan", "requirements"])
def test_code_waits_for_the_requirements(issue, args, before):
    lead(issue, *args)
    code, reports = issue.root / "notes.py", [issue.root / ".ah" / "report.json", issue.root.parent / "report.json"]
    assert edited(issue, code) == "deny"
    assert [edited(issue, path) for path in reports] == [None, None]
    issue.work(before)
    assert edited(issue, code) is None


def test_task_with_its_own_copy_leaves_the_main_clone_alone(issue):
    issue.git("switch", "-q", "main")
    lead(issue)
    issue.work("plan")
    copy = next(issue.root.glob(".ah/worktrees/**/tree"))
    other = issue.root / ".ah/worktrees/feature/8/tree"
    issue.git("worktree", "add", "-q", "-b", "feature/8", str(other))
    assert [edited(issue, path) for path in (issue.root / "notes.py", other / "notes.py", "notes.py")] == ["deny"] * 3
    assert edited(issue, copy / "notes.py") is None
    assert edited(issue, issue.root.parent / "report.json") is None
