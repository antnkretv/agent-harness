"""Workflows and their stages as owners of gates, texts, checks and settings for the core."""

from collections.abc import Iterator, Mapping
from functools import partial
from pathlib import Path
from typing import Any, Literal

from core.lib import yaml
from core.lib.json_schema import describe
from core.lib.refusal import INVALID, UNAVAILABLE, Refusal
from core.registry.declarations import Owner, Registry
from core.registry.typecheck import problem

from ..messages import msg
from .places import places, section, stage_of, steps


# В имени каталога вместо дефиса может стоять подчеркивание.
def name_of(directory: Path) -> str:
    """Returns the workflow or the stage a directory stands for."""
    return directory.name.replace("_", "-")


# Workflow проекта заменяет одноименный встроенный вместе с этапами. Без такой копии этапы проекта добавляются к
# встроенным. texts заменяет содержимое файлов: запуск идет по снимку, и файла на диске уже может не быть.
def owners(registry: Registry, config: Mapping[str, Any], texts: Mapping[Path, str] | None = None) -> Iterator[Owner]:
    """Returns workflows and stages of the release and of the project."""
    given = texts or {}
    project = registry.project_dir / "workflows"
    found = {**_files(registry.release.dir / "workflows", file="workflow.yaml"), **_files(project, file="workflow.yaml")}
    for name, [file, *same] in found.items():
        workflow = Owner(name, "workflow", file.parent,
                         partial(_twice, same[0], file) if same else partial(_workflow, registry, file.parent, given))
        yield workflow
        own = _files(file.parent / "stages", file="stage.yaml")
        beside = [path / "stages" for path in sorted(project.glob("*"))
                  if name_of(path) == name and not (path / "workflow.yaml").is_file()]
        added = _files(*beside, file="stage.yaml")
        for path in given:
            if path.name == "stage.yaml" and path.is_relative_to(file.parent) and name_of(path.parent) not in {**own, **added}:
                own[name_of(path.parent)] = [path]
        for stage in {**own, **added}:
            path, *others = [*own.get(stage, []), *added.get(stage, [])]
            if not others:
                declare = partial(_stage, registry, config, workflow, path.parent, given)
            elif path.is_relative_to(project):
                declare = partial(_twice, others[0], path)
            else:
                path = others[0]
                declare = partial(_taken, path, name)
            yield Owner(f"{name}.{stage}", "stage", path.parent, declare, parent=workflow)


def _files(*bases: Path, file: str) -> dict[str, list[Path]]:
    """Returns files <directory>/<file> of the bases by the name each directory stands for."""
    found: dict[str, list[Path]] = {}
    for path in (path for base in bases for path in sorted(base.glob(f"*/{file}"))):
        found.setdefault(name_of(path.parent), []).append(path)
    return found


def _twice(path: Path, other: Path) -> Mapping[str, Any]:
    raise Refusal(INVALID, f"{path}: {msg('name_twice', name_of(path.parent), other)}")


def _workflow(registry: Registry, directory: Path, texts: Mapping[Path, str]) -> Mapping[str, Any]:
    name = name_of(directory)
    data = _read(registry, directory / "workflow.yaml", texts, name)
    settings = {f"workflows.{name}.settings.{key}": setting for key, setting in data.get("settings", {}).items()}
    for key, declared in data.get("inputs", {}).items():
        settings[f"workflows.{name}.inputs.{key}"] = declared if isinstance(declared, dict) else {"type": declared}
    return {**data, "labels": [], "always": [], "config": settings}


# Конфиг вставляет шаги по местам, поэтому метки и приемка идут по местам.
def _stage(registry: Registry, config: Mapping[str, Any], workflow: Owner, directory: Path,
           texts: Mapping[Path, str]) -> Mapping[str, Any]:
    """Declares a stage."""
    data = _read(registry, directory / "stage.yaml", texts)
    changes = section(config, workflow.id)
    try:
        own = [place["id"] for place in places(workflow.data, changes) if stage_of(place) == name_of(directory)]
    except Refusal:   # негодный workflow.yaml называет сам workflow
        own = []
    found = [(place, step) for place in own for step in steps(data, changes, place)]
    accepted = [item if isinstance(item, str) else item["gate"] for _, step in found for item in step.get("acceptance", [])]
    return {**data, "labels": [*own, *(f"{place}.{step['id']}" for place, step in found)],
            "always": [gate for gate in dict.fromkeys(accepted) if gate != "checks"], "config": {}}


def _taken(path: Path, workflow: str) -> Mapping[str, Any]:
    raise Refusal(INVALID, f"{path}: {msg('stage_taken', name_of(path.parent), workflow, workflow)}")


# name - имя по каталогу workflow, файл обязан его повторить.
def _read(registry: Registry, path: Path, texts: Mapping[Path, str], name: str | None = None) -> dict[str, Any]:
    """Reads workflow.yaml or stage.yaml."""
    try:
        data: dict[str, Any] = yaml.load(texts[path] if path in texts else path.read_text(encoding="utf-8"))
        problems = registry.release.schemas.check(data, path.stem)
        text = describe(problems) if problems else problem(data["name"], Literal[name], "name") if name else None
    except (OSError, ValueError) as error:
        text = str(error)
    if text:
        built_in = path.is_relative_to(registry.release.dir)
        raise Refusal(UNAVAILABLE if built_in else INVALID, f"{path}: {text}")
    return data
