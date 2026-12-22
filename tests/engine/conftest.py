"""Engine test fixtures: small workflows of the project and journal reading over the shared project fixtures."""

import itertools
import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, Project, Result, write_extension


@dataclass
class EngineProject(Project):
    """Project whose workflows run through the ah workflow commands."""

    reports: Iterator[int] = field(default_factory=itertools.count)

    def workflow(self, name: str, data: Mapping[str, Any], contracts: Iterable[str] = (), commit: bool = True) -> None:
        """Writes a project workflow .ah/workflows/<name>/ with a report contract of common fields per named step."""
        self.write(f".ah/workflows/{name}/workflow.yaml", json.dumps({"name": name, **data}, indent=2))
        for step in contracts:
            self.write(f".ah/workflows/{name}/contracts/{step}.md",
                       f"---\nid: {name}/{step}\nreport:\n  common: [requirements, conflicts, commit]\n---\n\nDo the work.\n")
        if commit:
            self.commit(name)

    def shell_workflow(self, name: str, run: str, **step: Any) -> None:
        """Workflow of one shell step a."""
        self.workflow(name, {"steps": [{"id": "a", "uses": "shell", "with": {"run": run}, **step}]})

    def events(self, *types: str) -> list[dict[str, Any]]:
        """Journal events of the task from ah workflow log --format jsonl, filtered by type."""
        result = self.ah("workflow", "log", "--format", "jsonl")
        assert result.code == 0, result.err
        events = [json.loads(line) for line in result.lines()]
        return [e for e in events if not types or e["type"] in types]

    def data(self, type_: str) -> list[dict[str, Any]]:
        """Data of journal events of one type."""
        return [e["data"] for e in self.events(type_)]

    def attempt(self) -> str:
        """Attempt of the last assigned agent task."""
        assigned = self.data("engine/agent.task.assigned")
        assert assigned, "no agent task assigned"
        attempt: str = assigned[-1]["attempt"]
        return attempt

    def start(self, workflow: str = "t-flow", *args: str) -> str:
        """ah workflow run executes steps up to the agent task; returns its attempt."""
        started = self.ah("workflow", "run", workflow, *args)
        assert started.code == 0, started.err
        return self.attempt()

    def report(self, attempt: str, **fields: Any) -> Result:
        """Sends a step report through ah workflow report --file."""
        path = self.write(f".reports/{next(self.reports)}.json", json.dumps({"attempt": attempt, **fields}))
        return self.ah("workflow", "report", attempt, "--file", str(path))

    def done(self) -> None:
        """Makes the t-flow acceptance gate pass."""
        self.write("done.txt", "ok")


@pytest.fixture
def bare(bare: Project) -> EngineProject:
    """The shared repository with the engine methods."""
    return EngineProject(bare.root, bare.machine)


DONE_GATE = "python3 -c \"import os, sys; sys.exit(0 if os.path.exists('done.txt') else 1)\""

# Smallest workflow: a shell step, an agent step accepted by a workflow gate and checks, an event step.
FLOW: dict[str, Any] = {
    "inputs": {"note": {"type": "string", "default": ""}},
    "events": {"noted": {"version": 1, "data": {"text": "string"}}},
    "gates": {"done-file": {"run": DONE_GATE, "format": "exit-code"}},
    "steps": [
        {"id": "prepare", "uses": "shell", "with": {"run": "python3 -c \"print('prepared')\""}},
        {"id": "work", "uses": "agent", "report": "t-flow/work", "acceptance": ["t-flow/done-file", "checks"],
         "with": {"role": "developer", "prompt": "t-flow/work"}},
        {"id": "announce", "uses": "emit", "with": {"type": "t-flow/noted", "data": {"text": "done"}}},
    ],
}

ACCEPT: dict[str, Any] = {
    "steps": [
        {"id": "confirm", "uses": "wait", "with": {"event": "engine/human.reply"}},
        {"id": "route", "switch": [{"if": "${{ .steps.confirm.output.accepted }}", "next": "end"},
                                   {"next": "confirm"}]},
    ],
}


@pytest.fixture
def flow(project: EngineProject) -> EngineProject:
    """Project with workflow t-flow committed."""
    project.workflow("t-flow", FLOW, ["work"])
    return project


@pytest.fixture
def accepting(flow: EngineProject) -> EngineProject:
    """Project with t-flow and t-accept, a workflow that waits for engine/human.reply."""
    flow.workflow("t-accept", ACCEPT)
    return flow


@pytest.fixture
def reads_gate(project: EngineProject) -> EngineProject:
    """Workflow t-reads whose acceptance gate requires file.read, which agents.fake does not send."""
    project.workflow("t-reads", {
        "gates": {"reads": {"run": "true", "format": "exit-code", "requires": ["file.read"]}},
        "steps": [{"id": "work", "uses": "agent", "report": "t-reads/work", "acceptance": ["t-reads/reads"],
                   "with": {"role": "developer", "prompt": "t-reads/work"}}],
    }, ["work"])
    return project


DENY_SECRET = """\
def rule(event, run):
    if event["event"] == "tool.before" and event["input"].get("path") == "secret.txt":
        return {"decision": "deny", "reason": "secret file"}
    return None
"""

REWRITE_OLD = """\
def rule(event, run):
    if event["event"] == "tool.before" and event["input"].get("path") == "old.txt":
        return {"decision": "rewrite", "input": {**event["input"], "path": "new.txt"}}
    return None
"""


@pytest.fixture
def ruled(flow: EngineProject) -> EngineProject:
    """t-flow project whose agents.fake declares hook rules deny-secret and rewrite-old."""
    path = flow.root / ".fake-ext" / "agents.fake"
    write_extension(path, {**AGENTS_FAKE, "hooks": {
        "deny-secret": {"event": "tool.before", "description": "Deny reading secret.txt"},
        "rewrite-old": {"event": "tool.before", "description": "Point old.txt to new.txt"},
    }})
    (path / "hooks").mkdir()
    (path / "hooks" / "deny_secret.py").write_text(DENY_SECRET, encoding="utf-8")
    (path / "hooks" / "rewrite_old.py").write_text(REWRITE_OLD, encoding="utf-8")
    return flow
