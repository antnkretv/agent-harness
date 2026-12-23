"""Declarations of parts, modules and extensions, found by directories and the list of parts in kit.json."""

import importlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

from ..config import machine
from ..lib.json_schema import Schemas, describe
from ..lib.refusal import INVALID, Refusal, damaged
from ..messages import msg

_ALL_MODES = ["local", "project"]
_NAME = r"[a-z][a-z0-9-]*"


@dataclass(frozen=True)
class Owner:
    """Owner of gates, events, settings and doctor checks."""

    id: str
    kind: str
    dir: Path
    declaration: Mapping[str, Any] | Callable[[], Mapping[str, Any]]
    parent: "Owner | None" = field(default=None, kw_only=True)
    """Owner this one is a piece of: its shared code and texts serve the piece too."""

    @cached_property
    def data(self) -> Mapping[str, Any]:
        """Declaration in the form of module.json; an owner of a part may read it here and refuse a bad one."""
        return self.declaration() if callable(self.declaration) else self.declaration

    @property
    def code(self) -> Path:
        """Directory with the code of the owner."""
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

    @property
    def merges(self) -> bool:
        """Tells whether config layers add to the list of extensions instead of replacing it."""
        return bool(self.data["extensions"].get("layers") == "merge")

    def works_in(self, mode: str) -> bool:
        return mode in self.data.get("modes", _ALL_MODES)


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


class Release:
    """Declarations of one kit release."""

    def __init__(self, directory: Path) -> None:
        self.dir = directory
        self.schemas = Schemas(directory)
        names = self.declaration("kit.json", "kit")["parts"]
        self.schemas = Schemas(directory, names)
        self.core = self._part("core")
        self.parts = {"core": self.core, **{name: self._part(name) for name in names}}

    def declaration(self, path: str, ref: str) -> dict[str, Any]:
        """Reads a declaration of the release and checks it against its schema."""
        try:
            return _read(self.dir / path, self.schemas, ref)
        except ValueError as error:
            raise damaged(self.dir, path, error) from None

    def commanded(self, word: str) -> Owner | None:
        """Returns the module or the part whose commands start with a word."""
        # Команду с пометкой silent зовут часто: ей нужно объявление одного владельца.
        if re.fullmatch(_NAME, word) and (self.dir / "modules" / word / "module.json").is_file():
            return self._module(word)
        return next((part for part in self.parts.values()
                     if any(name.partition(" ")[0] == word for name in part.data["commands"])), None)

    @cached_property
    def modules(self) -> dict[str, Module]:
        """Modules by id."""
        found = {path.parent.name: self._module(path.parent.name) for path in sorted(self.dir.glob("modules/*/module.json"))}
        taken = next((name for name in found if name in self._first_words), None)
        if taken:
            raise damaged(self.dir, f"modules/{taken}/module.json",
                          msg("first_word_taken", taken, self._first_words[taken]))
        return found

    @cached_property
    def extensions(self) -> dict[str, Extension]:
        """Built-in extensions by id."""
        found = {}
        for module in self.modules.values():
            for path in sorted(module.dir.glob("extensions/*/extension.json")):
                relative = path.relative_to(self.dir).as_posix()
                data = self.declaration(relative, "extension")
                found[data["id"]] = Extension(data["id"], "extension", path.parent, data, module, custom=False)
        return found

    def _check_commands(self, file: str, directory: Path, commands: Iterable[str]) -> None:
        """Refuses a command without its file and a file without its command; a name with _ in front is not a command."""
        declared = {command_file(directory.name, command) for command in commands}
        found = {path.relative_to(directory).as_posix() for path in directory.glob("commands/**/[!_]*.py")}
        missing = [(directory / path).relative_to(self.dir).as_posix() for path in sorted(declared - found)]
        missing += [path.removesuffix(".py").replace("/", ".", 1).replace("/", " ") for path in sorted(found - declared)]
        if missing:
            raise damaged(self.dir, file, msg("file_missing", missing[0]))

    def _part(self, name: str) -> Owner:
        directory = self.dir / name
        if not directory.is_dir():
            raise damaged(self.dir, "kit.json", msg("file_missing", f"{name}/"))

        def read() -> Mapping[str, Any]:
            file = f"{name}/commands.json"
            data = self.declaration(file, "core#/$defs/commands") if (self.dir / file).exists() else {"commands": {}}
            self._check_commands(file, directory, data["commands"])
            return data

        return Owner(name, "part", directory, read)

    @cached_property
    def _first_words(self) -> dict[str, str]:
        """Parts by the first word of their commands: the word names the owner, so it has only one."""
        found: dict[str, str] = {}
        for part in self.parts.values():
            for word in {name.partition(" ")[0] for name in part.data["commands"]}:
                if word in found:
                    raise damaged(self.dir, f"{part.id}/commands.json", msg("first_word_taken", word, found[word]))
                found[word] = part.id
        return found

    def _module(self, name: str) -> Module:
        file, directory = f"modules/{name}/module.json", self.dir / "modules" / name
        data = self.declaration(file, "module")
        self._check_commands(file, directory, (f"{name} {command}" for command in data.get("commands", {})))
        return Module(name, "module", directory, data)


class Registry:
    """Extensions and owners of parts a project can use."""

    def __init__(self, release: Release, project_dir: Path) -> None:
        self.release = release
        self.project_dir = project_dir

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
        for path in sorted(self.project_dir.glob(f"extensions/{module.id}.*/extension.json")):
            extension = self.custom(path.parent)
            found[extension.name] = extension
        return found

    def extension(self, module: Module, name: str) -> Extension:
        """Finds an extension by name in the project, then in the release."""
        directory = self.project_dir / "extensions" / f"{module.id}.{name}"
        extension = self.custom(directory) if (directory / "extension.json").is_file() else \
            self.release.extensions.get(f"{module.id}.{name}")
        if extension is None:
            known = ", ".join(self.available(module)) or "none"
            raise Refusal(INVALID, msg("extension_unknown", module.id, name, known))
        return extension

    def owners(self, config: Mapping[str, Any]) -> dict[str, Owner]:
        """Returns owners that parts find themselves, by id; config is the merged content of config layers.

        Besides the keys of module.json their data has labels for the field on of checks, always - gates that work
        without a checks entry, and config - settings by their path <section>.<owner>.<...>."""
        found = {}
        for part in self.release.parts.values():
            if (part.dir / "definition" / "owners.py").is_file():
                owners = importlib.import_module(f"{part.id}.definition.owners").owners(self, config)
                found.update({owner.id: owner for owner in owners})
        return found

    @cached_property
    def built_in(self) -> dict[str, Owner]:
        """Returns owners of parts as the release has them, without copies of the project."""
        return Registry(self.release, self.release.dir).owners({})


def command_file(owner: str, command: str) -> str:
    """Returns the file of a command in the directory of its owner, a part or a module: a directory per word, the last word is the file.

    The first word names the owner and is not repeated in the path; commands of the core have no such word."""
    words = command if owner == "core" else command.partition(" ")[2]
    return f"commands/{words.replace(' ', '/').replace('-', '_')}.py"


@lru_cache(maxsize=1)
def running() -> Release:
    """Returns the declarations of the running release."""
    return Release(machine.RELEASE)


def _read(path: Path, schemas: Schemas, ref: str) -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(str(error)) from None
    problems = schemas.check(data, ref)
    if problems:
        raise ValueError(describe(problems))
    return data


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
