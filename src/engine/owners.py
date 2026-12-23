"""Workflows and their stages as owners of gates, texts, checks and settings for the core."""

from collections.abc import Iterator, Mapping
from functools import partial
from pathlib import Path
from typing import Any, Literal

from core.lib import yaml
from core.lib.json_schema import describe
from core.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry.declarations import Owner, Registry
from core.registry.typecheck import problem

from .messages import msg
from .places import places, section, stage_of, steps


def _read(registry: Registry, path: Path, name: str | None = None) -> dict[str, Any]:
    """Reads workflow.yaml or stage.yaml; name is the directory of the workflow, which its file repeats."""
    try:
        data: dict[str, Any] = yaml.load(path.read_text(encoding="utf-8"))
        problems = registry.release.schemas.check(data, path.stem)
        text = describe(problems) if problems else problem(data["name"], Literal[name], "name") if name else None
    except (OSError, ValueError) as error:
        text = str(error)
    if text:
        built_in = path.is_relative_to(registry.release.dir)
        raise Refusal(UNAVAILABLE if built_in else INVALID, f"{path}: {text}")
    return data


def _workflow(registry: Registry, directory: Path) -> Mapping[str, Any]:
    name = directory.name
    data = _read(registry, directory / "workflow.yaml", name)
    settings = {f"workflows.{name}.settings.{key}": setting for key, setting in data.get("settings", {}).items()}
    for key, declared in data.get("inputs", {}).items():
        settings[f"workflows.{name}.inputs.{key}"] = declared if isinstance(declared, dict) else {"type": declared}
    return {**data, "labels": [], "always": [], "config": settings}


def _stage(registry: Registry, config: Mapping[str, Any], workflow: Owner, directory: Path) -> Mapping[str, Any]:
    """Declares a stage; the config inserts steps by place, so labels and acceptance follow the places."""
    data = _read(registry, directory / "stage.yaml")
    changes = section(config, workflow.id)
    try:
        own = [place["id"] for place in places(workflow.data, changes) if stage_of(place) == directory.name]
    except Refusal:   # негодный workflow.yaml называет сам workflow
        own = []
    found = [(place, step) for place in own for step in steps(data, changes, place)]
    accepted = [item if isinstance(item, str) else item["gate"] for _, step in found for item in step.get("acceptance", [])]
    return {**data, "labels": [*own, *(f"{place}.{step['id']}" for place, step in found)],
            "always": [gate for gate in dict.fromkeys(accepted) if gate != "checks"], "config": {}}


def _taken(path: Path, workflow: str) -> Mapping[str, Any]:
    raise Refusal(INVALID, f"{path}: {msg('stage_taken', path.parent.name, workflow, workflow)}")


def owners(registry: Registry, config: Mapping[str, Any]) -> Iterator[Owner]:
    """Returns workflows and stages of the release and of the project.

    A workflow of the project replaces the built-in one with its stages. Without such a copy the project adds stages
    of its own next to the built-in ones."""
    project = registry.project_dir / "workflows"
    found = {path.parent.name: path.parent for base in (registry.release.dir / "workflows", project)
             for path in sorted(base.glob("*/workflow.yaml"))}
    for name, directory in found.items():
        workflow = Owner(name, "workflow", directory, partial(_workflow, registry, directory))
        yield workflow
        stages = {path.parent.name: path for path in sorted(directory.glob("stages/*/stage.yaml"))}
        added = {path.parent.name: path for path in sorted((project / name).glob("stages/*/stage.yaml"))}
        for stage, path in {**stages, **added}.items():
            declare = partial(_taken, path, name) if stages.get(stage, path) != path else \
                partial(_stage, registry, config, workflow, path.parent)
            yield Owner(f"{name}.{stage}", "stage", path.parent, declare, parent=workflow)
