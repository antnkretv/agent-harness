"""Fixtures for tests of the built-in workflows: their files and what ah doctor says about them."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from core.lib import yaml
from tests.conftest import SRC, Project


@dataclass
class Workflow:
    """Files of a built-in workflow: its places by id and its stages by name."""

    directory: Path
    data: dict[str, Any]
    places: dict[str, dict[str, Any]]
    stages: dict[str, dict[str, Any]]
    findings: list[str]

    def optional(self) -> set[str]:
        """Places a run may skip."""
        return {name for name, place in self.places.items() if place.get("optional")}

    def unread(self) -> set[str]:
        """Inputs of the workflow and of its stages that no expression reads."""
        found = {name for name in self.data.get("inputs", {}) if not self.reads(self.data, name)}
        return found | {f"{stage}.{name}" for stage, data in self.stages.items()
                        for name in data.get("inputs", {}) if not self.reads(data, name)}

    def reads(self, data: dict[str, Any], name: str) -> bool:
        return re.search(rf"\.inputs\.{name}\b(?!-)", json.dumps(data)) is not None

    def steps(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """Every step with the name of its stage."""
        return ((name, step) for name, data in self.stages.items() for step in data["steps"])

    def unnamed(self, *names: str) -> set[str]:
        """Agent steps that get one of these inputs from the run while their contract does not name it."""
        found = set()
        for stage, step in self.steps():
            if "report" in step:
                contract = self.directory / "stages" / stage.replace("-", "_") / "contracts" / \
                    f"{step['report'].rpartition('/')[2]}.md"
                named = re.findall(r"^- `([a-z-]+)`", contract.read_text(encoding="utf-8"), re.MULTILINE)
                found |= {f"{stage}.{step['id']}.{name}" for name in names if name in step["with"] and name not in named}
        return found

    def last(self) -> set[str]:
        """Places and steps that read the previous step: an insert of the project changes it.

        In the condition of a wait step it is the event the step looks at."""
        waits = {id(step["with"]) for _, step in self.steps() if step.get("uses") == "wait"}
        read = [("workflow", self.data)] + [(f"{name}.outputs", data.get("outputs")) for name, data in self.stages.items()]
        read += [(f"{stage}.{step['id']}", {key: value for key, value in step.items() if id(value) not in waits})
                 for stage, step in self.steps()]
        return {name for name, value in read if ".last." in json.dumps(value)}

    def emitted(self) -> set[str]:
        """Types of events the steps write."""
        return {step["with"]["type"] for _, step in self.steps() if step.get("uses") == "emit"}


@pytest.fixture
def workflow(request: pytest.FixtureRequest, project: Project) -> Workflow:
    """Workflow the test directory is named after; findings are what ah doctor says about its files."""
    name = request.path.parent.name
    directory = SRC / "workflows" / name
    data = yaml.load((directory / "workflow.yaml").read_text(encoding="utf-8"))
    stages = {path.parent.name.replace("_", "-"): yaml.load(path.read_text(encoding="utf-8"))
              for path in directory.glob("stages/*/stage.yaml")}
    lines = [line for line in project.ah("doctor").lines() if f"/workflows/{name}/" in line]
    return Workflow(directory, data, {place["id"]: place for place in data["stages"]}, stages, lines)
