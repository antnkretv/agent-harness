"""Fixtures for runs of issue-dev: stubs of module actions and gates and the reports of an agent."""

import re
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from core.lib import yaml
from tests.conftest import GIT_FAKE, VERSION, Project, Result, write_extension
from tests.engine.conftest import EngineProject

BRANCH = "feature/7-notes"
BUILT, PUSHED = "b" * 40, "c" * 40
MESSAGE = {"title": "feat: Add notes", "slots": {"summary": "Notes are kept"}}
COMMIT = {"type": "feat", "summary": "Add notes"}
SQUASH = {"type": "feat", "summary": "Add notes in one commit"}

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
STAND = {"name": "demo", "use": "environments.web", "modes": ["change"], "url": "https://demo.x"}
STANDS: dict[str, dict[str, Any]] = {"describe": STAND, "deploy": {"url": STAND["url"]}, "get-deploy": {"state": "success"}}
TRACKER_FAKE = {"id": "tracker.fake", "implements": "tracker", "run": "ext.py", "actions": ["get-issue", "link-change", "set-status"]}
CICD_FAKE = {"id": "cicd.fake", "implements": "cicd", "run": "ext.py", "actions": ["get-checks"]}

# Answers with the default changed by <root>/.fake/<owner>.<name>.json, the file Project.reply writes.
STUB = textwrap.dedent("""\
    import json
    from pathlib import Path

    def {function}(input):
        reply = Path(".fake/{owner}.{name}.json")
        answer = {{**{default!r}, **(json.loads(reply.read_text(encoding="utf-8")) if reply.exists() else {{}})}}
        if answer["status"] != "success":
            answer.pop("data", None)
        return answer
""")

# Report of every agent step by its id.
REPORTS: dict[str, dict[str, Any]] = {
    "plan": {"paths": ["notes.py"], "data": {
        "requirements": [{"id": 1, "text": "Notes are kept", "quote": "Keep notes", "status": "open"}],
        "context": [], "review": {}, "tests": [], "plan": "Write a file", "findings": [], "tasks": []}},
    "brief": {"data": {"summary": "Notes", "criteria": [{"requirement": 1, "check": "Open the file"}], "run": "make run"}},
    "implement": {"commit": COMMIT, "data": {"commands": []}},
    "revise": {"commit": COMMIT, "data": {"findings": [], "tasks": []}},
    "simplify": {"commit": COMMIT, "data": {"answers": {}, "message": MESSAGE, "squash": COMMIT}},
    "wrap-up": {"commit": COMMIT, "data": {"answers": {}, "message": MESSAGE, "squash": SQUASH}},
    "round": {"data": {"verdict": "approve", "verdicts": {"code": "approve"}, "body": "", "findings": []}},
    "fix": {"commit": COMMIT, "data": {"findings": []}},
    "verify": {"requirements": [{"id": 1, "status": "done", "evidence": []}], "data": {"scenarios": []}},
    "ready": {"commit": COMMIT, "data": {"findings": [], "threads": [], "advice": []}},
}


@dataclass
class IssueProject(EngineProject):
    """Project whose issue-dev runs go from the issue to the end on stubs."""

    said: Result = field(default_factory=lambda: Result(0, "", ""))
    log: list[dict[str, Any]] = field(default_factory=list)

    # Журнал читает отдельный процесс, поэтому между командами его читают один раз.
    def events(self, *types: str) -> list[dict[str, Any]]:
        """Journal events of the task as of the last command, filtered by type."""
        self.log = self.log or super().events()
        return [e for e in self.log if not types or e["type"] in types]

    def tell(self, *args: str, code: int = 0) -> None:
        """Runs an ah workflow command and keeps its answer."""
        self.said, self.log = self.ah("workflow", *args), []
        assert self.said.code == code, self.said.err or self.said.out

    # Форма у каждого шага своя, и чужой отчет движок не примет: порядок шагов проверяет сама сдача.
    def work(self, *steps: str, code: int = 0, **data: Any) -> None:
        """Hands in the reports of agent steps in this order; code is the exit of the last one, data replaces its form fields."""
        for number, step in enumerate(steps, 1):
            task = re.search(r"ah workflow report (\S+) --file", self.said.out)
            assert task, f"no task for {step}: {self.said.out}"
            report = REPORTS[step]
            last = number == len(steps)
            if last:
                report = {**report, "data": {**report["data"], **data}}
            self.said, self.log = self.report(task[1], **report), []
            assert self.said.code == (code if last else 0), f"{step}: {self.said.err or self.said.out}"

    def change(self, **fields: Any) -> None:
        """Changes the PR on the hosting."""
        self.reply("git.fake", "get-change", {"status": "success", "data": {**CHANGE, **fields}})

    def went(self, *names: str) -> list[str]:
        """Steps by id and actions by name in the order they began, only these names."""
        return [name for name, _ in self._began() if name in names]

    def given(self, name: str) -> list[dict[str, Any]]:
        """Input of a step or of an action every time it began."""
        return [input_ for began, input_ in self._began() if began == name]

    def waited(self) -> list[str]:
        """Steps that waited for something but an agent."""
        return [f"{e['stage']}.{e['step']}" for e in self.events("engine/step.waiting") if "attempt" not in e["data"]]

    def _began(self) -> list[tuple[str, dict[str, Any]]]:
        return [(e["data"]["uses"] if "." in e["data"]["uses"] else e["step"], e["data"].get("input", {}))
                for e in self.events("engine/step.started")]


@pytest.fixture
def issue(project: Project) -> IssueProject:
    """Project on the branch of the issue 7 with every action and gate of issue-dev stubbed."""
    found = IssueProject(project.root, project.machine)
    release = found.machine.cache / "kit" / VERSION
    for action, data in ACTIONS.items():
        name = action.replace("-", "_")
        write_stub(release / f"modules/git/actions/{name}.py", name, "git", action, {"status": "success", "data": data})
    workflow = release / "workflows" / "issue_dev"
    for file in (release / "modules/git/module.json", release / "modules/agents/module.json", workflow / "workflow.yaml",
                 *workflow.glob("stages/*/stage.yaml")):
        declared = yaml.load(file.read_text(encoding="utf-8"))
        owner = declared.get("id") or declared.get("name") or f"issue-dev.{file.parent.name.replace('_', '-')}"
        for gate, spec in declared.get("gates", {}).items():
            write_stub(file.parent / spec["run"], "gate", owner, gate, {"gate": f"{owner}/{gate}", "status": "success"})
    write_extension(found.fake("tracker.fake"), TRACKER_FAKE)
    found.manifest("git.fake", actions=[*GIT_FAKE["actions"], *(action for action in HOSTING if action not in GIT_FAKE["actions"])])
    found.config({"tracker": {"path": str(found.fake("tracker.fake"))}})
    found.commit("tracker")
    found.git("switch", "-qc", BRANCH)
    for action, data in HOSTING.items():
        found.reply("git.fake", action, {"status": "success", "data": data})
    found.reply("tracker.fake", "get-issue", {"status": "success", "data": ISSUE})
    return found


@pytest.fixture
def issue_ci(issue: IssueProject) -> IssueProject:
    """The same project with a stub of the CI."""
    write_extension(issue.fake("cicd.fake"), CICD_FAKE)
    issue.config({name: {"path": str(issue.fake(f"{name}.fake"))} for name in ("tracker", "cicd")})
    issue.commit("cicd")
    return issue


@pytest.fixture
def issue_stand(issue: IssueProject) -> IssueProject:
    """The same project with a stand for branches of tasks."""
    for action, data in STANDS.items():
        name = action.replace("-", "_")
        write_stub(issue.machine.cache / "kit" / VERSION / f"modules/environments/actions/{name}.py", name, "environments", action,
                   {"status": "success", "data": data})
    issue.config({"tracker": {"path": str(issue.fake("tracker.fake"))}, "environments": {"demo": {"use": "web", "modes": ["change"]}}})
    issue.commit("stand")
    return issue


def write_stub(path: Path, function: str, owner: str, name: str, default: Mapping[str, Any]) -> None:
    """Puts a stub in place of the code of an action or a gate."""
    path.parent.mkdir(exist_ok=True)
    path.write_text(STUB.format(function=function, owner=owner, name=name, default=default), encoding="utf-8")
