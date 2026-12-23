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

    def names(self) -> set[str]:
        """Inputs that name the task of a run."""
        return {name for name, spec in self.data.get("inputs", {}).items() if spec.get("task")}

    def unread(self) -> set[str]:
        """Inputs of the workflow and of its stages and data that no expression reads."""
        given = {spec.get("input") for spec in self.data.get("data", {}).values()}
        found = {name for name in self.data.get("inputs", {}) if name not in given and not self.reads(self.data, "inputs", name)}
        found |= {f"data.{name}" for name in self.data.get("data", {})
                  if not self.readers(name) and not self.reads(self.data, "data", name)}
        return found | {f"{stage}.{name}" for stage, data in self.stages.items() for root, part in (("inputs", "inputs"), ("data", "reads"))
                        for name in data.get(part, {}) if not self.reads(data, root, name)}

    def reads(self, data: dict[str, Any], root: str, name: str) -> bool:
        return re.search(rf"\.{root}\.{name}\b(?!-)", json.dumps(data)) is not None

    def writers(self, name: str) -> set[str]:
        """Stages that give the data a value."""
        return {stage for stage, data in self.stages.items() if data.get("writes", {}).get(name) is not None}

    def readers(self, name: str) -> dict[str, str]:
        """Stages that take the data and whether they require them."""
        return {stage: data["reads"][name] for stage, data in self.stages.items() if name in data.get("reads", {})}

    def unwritten(self) -> set[str]:
        """Data that no stage writes, no input gives and the engine does not write itself."""
        return {name for name, spec in self.data.get("data", {}).items()
                if not self.writers(name) and "input" not in spec and spec.get("kind") != "failure"}

    def carried(self) -> set[str]:
        """Inputs of places that take their value from what another stage did: the data have a way of their own."""
        return {f"{name}.{key}" for name, place in self.places.items() for key, value in place.get("with", {}).items()
                if re.search(r"\.(data|stages)\.", str(value))}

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

    # Вставка проекта его меняет. В условии шага wait это событие, которого он ждет.
    def last(self) -> set[str]:
        """Places and steps that read the previous step."""
        waits = {id(step["with"]) for _, step in self.steps() if step.get("uses") == "wait"}
        read = [("workflow", self.data)] + [(f"{name}.writes", data.get("writes")) for name, data in self.stages.items()]
        read += [(f"{stage}.{step['id']}", {key: value for key, value in step.items() if id(value) not in waits})
                 for stage, step in self.steps()]
        return {name for name, value in read if ".last." in json.dumps(value)}

    def emitted(self) -> set[str]:
        """Types of events the steps write."""
        return {step["with"]["type"] for _, step in self.steps() if step.get("uses") == "emit"}


# findings - что говорит ah doctor о его файлах.
@pytest.fixture
def workflow(request: pytest.FixtureRequest, project: Project) -> Workflow:
    """Workflow the test directory is named after."""
    name = request.path.parent.name
    directory = SRC / "workflows" / name
    data = yaml.load((directory / "workflow.yaml").read_text(encoding="utf-8"))
    stages = {path.parent.name.replace("_", "-"): yaml.load(path.read_text(encoding="utf-8"))
              for path in directory.glob("stages/*/stage.yaml")}
    lines = [line for line in project.ah("doctor").lines() if f"/workflows/{name}/" in line]
    return Workflow(directory, data, {place["id"]: place for place in data["stages"]}, stages, lines)
