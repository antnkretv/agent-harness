"""Declarations read from directories: the core never lists modules or products."""

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any, Literal

from ..config import machine
from ..lib import yaml
from ..lib.json_schema import Schemas, describe
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal

ALL_MODES = ["local", "project"]


@dataclass(frozen=True)
class Owner:
    """Owner of gates, events, hook rules, settings and doctor checks."""

    id: str
    kind: Literal["core", "module", "extension", "workflow"]
    dir: Path
    data: Mapping[str, Any]

    @property
    def code(self) -> Path:
        """Directory with gates/, hooks/ and doctor/ of the owner."""
        return self.dir

    @property
    def settings(self) -> Mapping[str, Any]:
        declared: Mapping[str, Any] = self.data.get("settings", {})
        return declared


@dataclass(frozen=True)
class Module(Owner):
    """Module contract."""

    @property
    def actions(self) -> Mapping[str, Any]:
        declared: Mapping[str, Any] = self.data.get("actions", {})
        return declared

    @property
    def limit(self) -> int | None:
        """Largest number of enabled extensions; None means no limit."""
        value: int | None = self.data["extensions"].get("max")
        return value

    @property
    def single(self) -> bool:
        return self.limit == 1

    @property
    def is_map(self) -> bool:
        """Tells whether the project names the keys of the section."""
        return "*" in self.settings

    def works_in(self, mode: str) -> bool:
        return mode in self.data.get("modes", ALL_MODES)


@dataclass(frozen=True)
class Extension(Owner):
    """Implementation of a module contract."""

    module: Module
    custom: bool

    @property
    def name(self) -> str:
        return self.id.partition(".")[2]

    @property
    def package(self) -> str:
        return self.id.replace(".", "_").replace("-", "_")

    @property
    def code(self) -> Path:
        return self.dir if self.custom else self.dir / self.package

    @property
    def actions(self) -> list[str]:
        declared: list[str] = self.data.get("actions", [])
        return declared


def _read(path: Path, schemas: Schemas, ref: str) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(str(error)) from None
    problems = schemas.check(data, ref)
    if problems:
        raise ValueError(describe(problems))
    return data


class Release:
    """Declarations of one kit release."""

    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self.schemas = Schemas(directory / "core" / "schemas")
        self.core = Owner("core", "core", directory / "core", {
            name: self._declaration(f"core/{name}.json", f"core#/$defs/{name}")
            for name in ("events", "hooks", "doctor")})
        self.commands: dict[str, Any] = self._declaration("core/commands.json", "core#/$defs/commands")["commands"]

    def _declaration(self, path: str, ref: str) -> dict[str, Any]:
        try:
            return _read(self.dir / path, self.schemas, ref)
        except ValueError as error:
            raise self._damaged(path, error) from None

    def _damaged(self, path: str, problem: object) -> Refusal:
        return Refusal(UNAVAILABLE, msg("release_damaged", self.dir.name, f"{path}: {problem}", self.dir))

    @cached_property
    def first_words(self) -> set[str]:
        """First words of core commands; a module name is the first word of its commands and may not repeat them."""
        return {name.partition(" ")[0] for name in self.commands}

    @cached_property
    def modules(self) -> dict[str, Module]:
        """Modules by id."""
        found = {path.parent.name: Module(path.parent.name, "module", path.parent, self._declaration(
            path.relative_to(self.dir).as_posix(), "module"))
            for path in sorted(self.dir.glob("modules/*/module.json"))}
        taken = next((name for name in found if name in self.first_words), None)
        if taken:
            raise self._damaged(f"modules/{taken}/module.json", msg("module_name_taken", taken))
        return found

    @cached_property
    def extensions(self) -> dict[str, Extension]:
        """Built-in extensions by id."""
        found = {}
        for module in self.modules.values():
            for path in sorted(module.dir.glob("extensions/*/extension.json")):
                relative = path.relative_to(self.dir).as_posix()
                data = self._declaration(relative, "extension")
                found[data["id"]] = Extension(data["id"], "extension", path.parent, data, module, custom=False)
        return found


@lru_cache(maxsize=1)
def running() -> Release:
    """Returns the declarations of the running release."""
    return Release(machine.RELEASE)


def _contract_problem(data: Mapping[str, Any], module: Module | None, directory: Path) -> str | None:
    if module is None:
        return msg("declaration_module", data["implements"])
    if data["id"].partition(".")[0] != module.id:
        return msg("declaration_id", module.id)
    declared = {name for name, action in module.actions.items() if action["by"] == "extension"}
    unknown = sorted(set(data.get("actions", [])) - declared)
    if unknown:
        return msg("declaration_action", unknown[0], module.id)
    if data.get("actions") and "run" not in data:
        return msg("declaration_no_run")
    if "run" in data and not (directory / data["run"]).is_file():
        return msg("file_missing", data["run"])
    return None


class Registry:
    """Extensions and workflows a project can use."""

    def __init__(self, release: Release, project_dir: Path) -> None:
        self.release = release
        self._project = project_dir
        self._workflow = lru_cache(maxsize=None)(self._read_workflow)

    def custom(self, directory: Path) -> Extension:
        """Loads a project extension and checks it against the module contract."""
        path = directory / "extension.json"
        try:
            data = _read(path, self.release.schemas, "extension")
        except ValueError as error:
            raise Refusal(INVALID, f"{path}: {error}") from None
        module = self.release.modules.get(data["implements"])
        problem = _contract_problem(data, module, directory)
        if problem or module is None:
            raise Refusal(INVALID, f"{path}: {problem}")
        return Extension(data["id"], "extension", directory, data, module, custom=True)

    def available(self, module: Module) -> dict[str, Extension]:
        """Returns extensions of a module by name; one in .ah/extensions/ replaces the built-in one."""
        found = {ext.name: ext for ext in self.release.extensions.values() if ext.module is module}
        for path in sorted(self._project.glob(f"extensions/{module.id}.*/extension.json")):
            extension = self.custom(path.parent)
            found[extension.name] = extension
        return found

    def extension(self, module: Module, name: str) -> Extension:
        """Finds an extension by name in the project, then in the release."""
        directory = self._project / "extensions" / f"{module.id}.{name}"
        extension = self.custom(directory) if (directory / "extension.json").is_file() else \
            self.release.extensions.get(f"{module.id}.{name}")
        if extension is None:
            known = ", ".join(self.available(module)) or "none"
            raise Refusal(INVALID, msg("extension_unknown", module.id, name, known))
        return extension

    @cached_property
    def workflow_dirs(self) -> dict[str, Path]:
        """Workflow directories by name; a project workflow replaces the built-in one."""
        return {path.parent.name: path.parent for base in (self.release.dir, self._project)
                for path in sorted(base.glob("workflows/*/workflow.yaml"))}

    def workflow(self, name: str) -> Owner:
        """Returns a workflow whose declaration passes the schema."""
        return self._workflow(name)

    def _read_workflow(self, name: str) -> Owner:
        directory = self.workflow_dirs.get(name)
        if directory is None:
            raise Refusal(INVALID, msg("workflow_unknown", name, ", ".join(self.workflow_dirs)))
        path = directory / "workflow.yaml"
        built_in = directory.is_relative_to(self.release.dir)
        try:
            data = yaml.load(path.read_text(encoding="utf-8"))
            problems = self.release.schemas.check(data, "workflow")
            text = describe(problems) if problems else "" if data["name"] == name else msg("declaration_name", name)
        except (OSError, ValueError) as error:
            text = str(error)
        if text:
            raise Refusal(UNAVAILABLE if built_in else INVALID, f"{path}: {text}")
        return Owner(name, "workflow", directory, data)

    def workflows(self) -> Iterator[Owner]:
        """Iterates over all workflows."""
        yield from map(self.workflow, self.workflow_dirs)

    def valid_workflows(self) -> Iterator[Owner]:
        """Iterates over valid workflows; invalid ones are findings of the config check."""
        for name in self.workflow_dirs:
            try:
                yield self.workflow(name)
            except Refusal:
                continue
