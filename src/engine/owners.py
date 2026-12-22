"""Workflows as owners of gates, checks and settings for the core."""

from collections.abc import Iterator, Mapping
from functools import partial
from pathlib import Path
from typing import Any

from core.lib import yaml
from core.lib.json_schema import describe
from core.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry.declarations import Owner, Registry

from .messages import msg

# Их задает только проект: описание workflows.<имя>.inputs в config.schema.json.
_MERGE_INPUTS = {"rounds", "review", "checks", "merge"}


def _read(registry: Registry, name: str, directory: Path) -> dict[str, Any]:
    path = directory / "workflow.yaml"
    try:
        data: dict[str, Any] = yaml.load(path.read_text(encoding="utf-8"))
        problems = registry.release.schemas.check(data, "workflow")
        text = describe(problems) if problems else "" if data["name"] == name else msg("workflow_name", name)
    except (OSError, ValueError) as error:
        text = str(error)
    if text:
        built_in = directory.is_relative_to(registry.release.dir)
        raise Refusal(UNAVAILABLE if built_in else INVALID, f"{path}: {text}")
    return data


def _inserted(section: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """Iterates over steps the project inserts into a workflow."""
    for part in ("before", "after"):
        for steps in section.get(part, {}).values():
            yield from steps


def _declaration(registry: Registry, config: Mapping[str, Any], name: str, directory: Path) -> Mapping[str, Any]:
    data = _read(registry, name, directory)
    steps = [*data["steps"], *_inserted(config.get("workflows", {}).get(name, {}))]
    accepted = [item if isinstance(item, str) else item["gate"] for step in steps for item in step.get("acceptance", [])]
    settings = {f"workflows.{name}.settings.{key}": setting for key, setting in data.get("settings", {}).items()}
    for key, declared in data.get("inputs", {}).items():
        setting = dict(declared) if isinstance(declared, dict) else {"type": declared}
        settings[f"workflows.{name}.inputs.{key}"] = {**setting, "layer": "project"} if key in _MERGE_INPUTS else setting
    return {**data, "labels": [step["id"] for step in steps], "always": [gate for gate in accepted if gate != "checks"],
            "config": settings}


def owners(registry: Registry, config: Mapping[str, Any]) -> Iterator[Owner]:
    """Returns workflows of the release and of the project; a workflow of the project replaces the built-in one."""
    found = {path.parent.name: path.parent for base in (registry.release.dir, registry.project_dir)
             for path in sorted(base.glob("workflows/*/workflow.yaml"))}
    for name, directory in found.items():
        yield Owner(name, "workflow", directory, partial(_declaration, registry, config, name, directory))
