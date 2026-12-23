"""Fixtures for tests of the built-in workflows: their files and what ah doctor says about them."""

import json
import re
from dataclasses import dataclass
from typing import Any

import pytest

from core.lib import yaml
from tests.conftest import SRC, Project


@dataclass
class Workflow:
    """Files of a built-in workflow: its places by id and its stages by name."""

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

    def emitted(self) -> set[str]:
        """Types of events the steps write."""
        return {step["with"]["type"] for data in self.stages.values() for step in data["steps"] if step.get("uses") == "emit"}


@pytest.fixture
def workflow(request: pytest.FixtureRequest, project: Project) -> Workflow:
    """Workflow the test directory is named after; findings are what ah doctor says about its files."""
    name = request.path.parent.name
    directory = SRC / "workflows" / name
    data = yaml.load((directory / "workflow.yaml").read_text(encoding="utf-8"))
    stages = {path.parent.name: yaml.load(path.read_text(encoding="utf-8")) for path in directory.glob("stages/*/stage.yaml")}
    lines = [line for line in project.ah("doctor").lines() if f"/workflows/{name}/" in line]
    return Workflow(data, {place["id"]: place for place in data["stages"]}, stages, lines)
