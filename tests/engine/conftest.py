"""Engine test fixtures: small workflows of the project and journal reading over the shared project fixtures."""

import itertools
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from tests.conftest import AGENTS_FAKE, Project, Result, write_extension


@dataclass
class EngineProject(Project):
    """Project whose workflows run through the ah workflow commands."""

    reports: Iterator[int] = field(default_factory=itertools.count)

    def workflow(self, name: str, stages: Mapping[str, Any], places: Iterable[Mapping[str, Any]] | None = None,
                 commit: bool = True, **fields: Any) -> None:
        """Writes a project workflow with its stages, each of them a list of steps or the fields of stage.yaml.

        Places default to the stages in their order. A report of an agent step gets a contract of common fields."""
        files = {"workflow": {"name": name, "version": 1, **fields, "stages": list(places or ({"id": s} for s in stages))}}
        for stage, data in stages.items():
            files[f"stages/{stage}/stage"] = {
                "description": stage, **(data if isinstance(data, Mapping) else {"steps": data})}
        for file, data in files.items():
            self.write(f".ah/workflows/{name}/{file}.yaml", json.dumps(data, indent=2))
            for step in data.get("steps", []):
                if "report" in step:
                    self.contract(step["report"], "  common: [requirements, conflicts, commit]")
        if commit:
            self.commit(name)

    def contract(self, report: str, form: str, text: str = "Do the work.") -> None:
        """Writes the contract <workflow>.<stage>/<name> of a step."""
        owner, _, name = report.partition("/")
        workflow, _, stage = owner.partition(".")
        self.write(f".ah/workflows/{workflow}/stages/{stage}/contracts/{name}.md",
                   f"---\nid: {report}\nreport:\n{form}\n---\n\n{text}\n")

    def shell_workflow(self, name: str, run: str, **step: Any) -> None:
        """Workflow of one shell step a in the stage main."""
        self.workflow(name, {"main": [{"id": "a", "uses": "shell", "with": {"run": run}, **step}]})

    def events(self, *types: str) -> list[dict[str, Any]]:
        """Journal events of the task from ah workflow log show, all runs in their order, filtered by type."""
        result = self.ah("workflow", "log", "show", "--take", "1000")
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


GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def begun(result: Result) -> str:
    """Id of the run ah workflow run starts or continues: its answer starts with it."""
    assert result.code == 0, result.err
    found = re.fullmatch(f"Correlation ID: ({GUID})", result.out.splitlines()[0])
    assert found
    return found[1]


@pytest.fixture
def bare(bare: Project) -> EngineProject:
    """The shared repository with the engine methods."""
    return EngineProject(bare.root, bare.machine)


DONE_GATE = "python3 -c \"import os, sys; sys.exit(0 if os.path.exists('done.txt') else 1)\""


def agent(report: str, *gates: Any, **given: Any) -> dict[str, Any]:
    """Agent step that takes its name from its contract <workflow>.<stage>/<name>."""
    return {"id": report.rpartition("/")[2], "uses": "agent", "report": report, "acceptance": [*gates, "checks"],
            "with": {"role": "developer", "prompt": report, **given}}


# Smallest workflow: a shell step and an agent step accepted by a stage gate and checks, then a stage with an event.
FLOW: dict[str, Any] = {
    "inputs": {"note": {"type": "string", "default": ""}},
    "events": {"noted": {"version": 1, "data": {"text": "string"}}},
    "places": [{"id": "make", "with": {"note": "${{ .inputs.note }}"}}, {"id": "tell"}],
    "stages": {
        "make": {
            "inputs": {"note": {"type": "string", "default": ""}},
            "gates": {"done-file": {"run": DONE_GATE, "format": "exit-code"}},
            "steps": [{"id": "prepare", "uses": "shell", "with": {"run": "python3 -c \"print('prepared')\""}},
                      agent("t-flow.make/work", "t-flow.make/done-file")],
        },
        "tell": [{"id": "announce", "uses": "emit", "with": {"type": "t-flow/noted", "data": {"text": "done"}}}],
    },
}

# A stage that waits for a human, returns findings and knows neither its place nor who fixes them.
ASK: dict[str, Any] = {
    "inputs": {"subject": {"type": "string"}},
    "writes": {"feedback": "${{ .steps.reply.output.text }}"},
    "steps": [
        {"id": "reply", "uses": "wait", "with": {"event": "engine/human.reply"}},
        {"id": "verdict", "switch": [{"if": "${{ .steps.reply.output.accepted }}", "next": "end"}, {"next": "fail"}]},
    ],
}


def echo(value: str) -> list[dict[str, Any]]:
    """Steps of a stage that appends a value to seen.txt."""
    return [{"id": "write", "uses": "shell", "with": {"run": f"echo {value} >> seen.txt"}}]


@pytest.fixture
def flow(project: EngineProject) -> EngineProject:
    """Project with workflow t-flow committed."""
    project.workflow("t-flow", **FLOW)
    return project


def said(name: str) -> str:
    """Text of the data in an expression, none without a value."""
    return f'${{{{ .data.{name} != null ? .data.{name} : "none" }}}}'


def works(name: str) -> dict[str, Any]:
    """Stage that takes the findings of a human, appends <name>-<findings or none> to seen.txt and leaves no findings."""
    return {"reads": {"feedback": "optional"}, "writes": {"feedback": None},
            "steps": echo(f"{name}-{said('feedback')}")}


@pytest.fixture
def accepting(flow: EngineProject) -> EngineProject:
    """Project with t-flow and t-accept, whose human findings return to the stage draft."""
    flow.workflow("t-accept", {"draft": works("draft"), "ask": ASK}, [
        {"id": "draft", "maxIterations": "${{ .inputs.replies }}"},
        {"id": "draft-ask", "stage": "ask", "optional": True, "if": "${{ .run.attended }}",
         "maxIterations": "${{ .inputs.replies }}", "with": {"subject": "The draft"}, "onFailure": "draft"},
    ], inputs={"replies": {"type": "string", "default": "max"}}, data={"feedback": {"type": "string"}})
    return flow


@pytest.fixture
def reads_gate(project: EngineProject) -> EngineProject:
    """Workflow t-reads whose acceptance gate requires file.read, which agents.fake does not send."""
    project.workflow("t-reads", {"main": {
        "gates": {"reads": {"run": "true", "format": "exit-code", "requires": ["file.read"]}},
        "steps": [agent("t-reads.main/work", "t-reads.main/reads")]}})
    return project


# Writes down what the engine gives a gate, so a test sees that the report and the diff are enough.
GIVEN_GATE = """\
import json
from pathlib import Path

def gate(input):
    Path(".fake/given.json").write_text(json.dumps(input), encoding="utf-8")
    return {"gate": input["gate"], "status": "success"}
"""


@pytest.fixture
def wrapped(project: EngineProject) -> EngineProject:
    """Workflow t-wrap whose agent step hands the work to the procedure build of agents.fake."""
    write_extension(project.fake("agents.fake"), {**AGENTS_FAKE, "procedures": {"build": {"prompt": "prompts/build.md"}}})
    project.write(".fake-ext/agents.fake/prompts/build.md", "Build it your own way.\n")
    project.write(".fake/.keep", "")
    project.write(".ah/workflows/t-wrap/stages/main/gates/given.py", GIVEN_GATE)
    project.workflow("t-wrap", {"main": {
        "gates": {"given": {"run": "gates/given.py", "format": "sarif"}},
        "steps": [agent("t-wrap.main/work", "t-wrap.main/given", procedure={"from": "fake", "name": "build"})]}})
    return project


DENY_SECRET = """\
def rule(event, run):
    if event["event"] == "tool.before" and event["input"].get("path") == "secret.txt":
        return {"decision": "deny", "reason": "secret file"}
    return None
"""


@pytest.fixture
def ruled(flow: EngineProject) -> EngineProject:
    """t-flow project whose agents.fake declares the hook rule deny-secret."""
    path = flow.root / ".fake-ext" / "agents.fake"
    write_extension(path, {**AGENTS_FAKE, "hooks": {
        "deny-secret": {"event": "tool.before", "description": "Deny reading secret.txt"},
    }})
    (path / "hooks").mkdir()
    (path / "hooks" / "deny_secret.py").write_text(DENY_SECRET, encoding="utf-8")
    return flow
