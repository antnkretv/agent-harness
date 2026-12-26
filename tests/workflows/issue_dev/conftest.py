"""Fixtures for runs of issue-dev: answers of the module actions and the reports of an agent."""

from dataclasses import dataclass
from typing import Any, ClassVar

import pytest

from tests.conftest import Project
from tests.workflows.conftest import WorkflowProject

BRANCH = "feature/7-notes"
BUILT, PUSHED = "b" * 40, "c" * 40
MESSAGE = {"title": "feat: Add notes", "slots": {"summary": "Notes are kept"}}
COMMIT = {"type": "feat", "summary": "Add notes"}
SQUASH = {"type": "feat", "summary": "Add notes in one commit"}
PLAN_REVIEWERS = ("requirements", "architecture", "performance", "complexity")
REVIEWERS = ("code", "requirements", "architecture", "project-rules")
FINDING = {"ruleId": "review/code", "message": {"text": "Notes are lost"}}
CHANGES: dict[str, Any] = {"verdict": "changes", "verdicts": {**dict.fromkeys(REVIEWERS, "approve"), "code": "changes"}, "findings": [FINDING]}
"""Fields of a round whose reviewer code asks for changes."""

ISSUE = {"key": "7", "url": "https://x/issues/7", "title": "Notes", "body": "Keep notes in a file", "status": "open",
         "labels": [], "assignees": [], "comments": []}
CHANGE = {"number": 12, "url": "https://x/12", "state": "open", "draft": False, "labels": [], "base": "main", "head": BRANCH,
          "headSha": PUSHED, "files": [], "body": "", "comments": [], "reviews": [], "threads": []}

# What the actions of the git module answer: its own code and its extension.
ACTIONS: dict[str, dict[str, Any]] = {
    "start": {"branch": BRANCH, "base": "main", "taskDir": f".ah/worktrees/{BRANCH}/"},
    "sync-base": {"head": "a" * 40, "conflicts": []},
    "commit": {"commit": BUILT, "title": "feat: Add notes", "files": ["notes.py"]},
    "head": {"head": BUILT},
    "squash": {"commit": "d" * 40, "head": "d" * 40},
    "push": {"head": PUSHED},
    "cleanup": {"removed": [BRANCH], "kept": []},
}
HOSTING: dict[str, dict[str, Any]] = {
    "get-change": CHANGE,
    "open-change": {"number": 12, "url": "https://x/12", "created": True, "link": "Closes"},
    "mark-ready": {},
    "merge": {"sha": "e" * 40},
    "reply-thread": {"id": "1", "url": "https://x/12#1"},
    "label": {},
    "get-review": {"id": "", "verdict": "", "body": "", "findings": []},
}
TRACKER: dict[str, dict[str, Any]] = {"get-issue": ISSUE, "link-change": {}, "set-status": {}}
STAND = {"name": "demo", "use": "environments.web", "modes": ["change"], "url": "https://demo.x"}
STANDS: dict[str, dict[str, Any]] = {"describe": STAND, "deploy": {"url": STAND["url"]}, "get-deploy": {"state": "success"}}

REQUIREMENT = {"id": 1, "text": "Notes are kept", "quote": "Keep notes in a file", "status": "open"}
DONE = {"id": 1, "status": "done", "evidence": [{"kind": "command", "command": "make test", "exitCode": 0}]}


@dataclass
class IssueProject(WorkflowProject):
    """Project whose issue-dev runs go from the issue to the end."""

    REPORTS: ClassVar[dict[str, dict[str, Any]]] = {
        "plan": {"paths": ["notes.py"], "data": {
            "requirements": [REQUIREMENT], "context": ["Notes"], "review": dict.fromkeys(PLAN_REVIEWERS, "нет"), "tests": [], "plan": "Write a file", "findings": [], "tasks": []}},
        "requirements": {"paths": ["notes.py"], "data": {"requirements": [REQUIREMENT], "context": ["Notes"]}},
        "brief": {"data": {"summary": "Notes", "criteria": [{"requirement": 1, "check": "Open the file"}], "run": "make run"}},
        "implement": {"commit": COMMIT, "requirements": [DONE], "data": {"commands": []}},
        "revise": {"commit": COMMIT, "data": {"findings": [{"quote": "Sort the notes", "kind": "defect", "requirement": 1}], "tasks": []}},
        "simplify": {"commit": COMMIT, "data": {"answers": {}, "message": MESSAGE, "squash": COMMIT}},
        "wrap-up": {"commit": COMMIT, "data": {"answers": {}, "message": MESSAGE, "squash": SQUASH}},
        "round": {"data": {"verdict": "approve", "verdicts": dict.fromkeys(REVIEWERS, "approve"), "body": "", "findings": []}},
        "fix": {"commit": COMMIT, "data": {"findings": [{"id": "1", "resolution": "rejected", "reason": "A test keeps them"}]}},
        "verify": {"requirements": [DONE], "data": {"scenarios": []}},
        "ready": {"commit": COMMIT, "data": {"findings": [], "threads": [], "advice": [], "message": {}}},
    }

    def change(self, **fields: Any) -> None:
        """Changes the PR on the hosting."""
        self.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, **fields}})

    def settle(self, **sections: Any) -> None:
        """Commits sections of the config next to the one of the tracker."""
        self.config({"tracker": {"path": str(self.fake("tracker.fake"))}, **sections})
        self.commit("config")


@pytest.fixture
def issue(project: Project) -> IssueProject:
    """Project on the branch of the issue 7 with the actions and gates of the modules stubbed."""
    found = IssueProject(project.root, project.machine)
    found.stub("git", ACTIONS)
    found.stub_gates("git", "agents")
    found.hosting(HOSTING)
    found.connect("tracker", TRACKER)
    found.settle()
    found.git("switch", "-qc", BRANCH)
    return found


@pytest.fixture
def issue_ci(issue: IssueProject) -> IssueProject:
    """The same project with a stub of the CI."""
    issue.settle(cicd=issue.connect("cicd", {"get-checks": {}}))
    return issue


@pytest.fixture
def issue_stand(issue: IssueProject) -> IssueProject:
    """The same project with a stand for branches of tasks."""
    issue.stub("environments", STANDS)
    issue.settle(environments={"demo": {"use": "web", "modes": ["change"], "url": STAND["url"]}})
    return issue
