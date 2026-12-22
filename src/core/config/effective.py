"""Effective config: owner defaults, three layers, secrets and the source of each value."""

import copy
import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from ..api.types import InstallMode, Sourced, ValueSource
from ..lib import yaml
from ..lib.json_schema import describe, member_schemas
from ..names import AGENTS
from ..refusal import INVALID, Refusal
from ..registry.declarations import Extension, Module, Owner, Registry
from ..registry.typecheck import problem, short
from . import machine
from .project import Project

Path_ = tuple[str, ...]

HIDDEN = "***"

# Их задает только проект: описание workflows.<имя>.inputs в config.schema.json.
_MERGE_INPUTS = {"rounds", "review", "checks", "merge"}


class Layer(NamedTuple):
    """One config file."""

    source: ValueSource
    file: Path
    data: dict[str, Any]


@dataclass
class Entry:
    """Enabled extension with the parts of its settings by layer."""

    extension: Extension
    parts: list[tuple[Layer, dict[str, Any]]]
    prefix: Path_ = ()


@dataclass
class Values:
    """Tree of effective values with the origin of each leaf."""

    tree: dict[str, Any] = field(default_factory=dict)
    origin: dict[Path_, tuple[ValueSource, str | None]] = field(default_factory=dict)

    def put(self, path: Path_, value: Any, source: ValueSource, file: str | None = None) -> None:
        """Sets a value; an object is merged key by key, anything else replaces the previous value."""
        node = self.tree
        for depth, name in enumerate(path[:-1]):
            self.origin.pop(path[:depth + 1], None)
            child = node.get(name)
            node[name] = node = child if isinstance(child, dict) else {}
        old = node.get(path[-1])
        # Пустой словарь слоя ничего не меняет: иначе checks: {} личного слоя снял бы гейты проекта.
        if isinstance(value, dict) and (value or isinstance(old, dict)):
            if not isinstance(old, dict):
                self.drop(path)
                node[path[-1]] = {}
            for key, item in value.items():
                self.put((*path, str(key)), item, source, file)
            return
        self.drop(path)
        node[path[-1]] = value
        self.origin[path] = (source, file)

    def drop(self, path: Path_) -> None:
        """Forgets the origin of a value and of everything inside it."""
        for known in [known for known in self.origin if known[:len(path)] == path]:
            del self.origin[known]

    def find(self, key: str) -> Path_ | None:
        """Splits a dotted key by the keys of the tree, which may have dots themselves."""
        def walk(node: Any, rest: str, path: Path_) -> Path_ | None:
            if not isinstance(node, dict):
                return None
            for name in node:
                if rest == name:
                    return (*path, name)
                if rest.startswith(name + "."):
                    found = walk(node[name], rest[len(name) + 1:], (*path, name))
                    if found:
                        return found
            return None
        return walk(self.tree, key, ())

    def at(self, path: Path_) -> Any:
        node: Any = self.tree
        for name in path:
            if not isinstance(node, dict) or name not in node:
                return None
            node = node[name]
        return node

    def sourced(self, path: Path_) -> Sourced:
        """Returns the value; the source of an object is the last layer that set something in it."""
        found = [origin for known, origin in self.origin.items() if known[:len(path)] == path]
        order = list(ValueSource.__args__)  # type: ignore[attr-defined]
        source, file = max(found, key=lambda item: order.index(item[0]), default=("default", None))
        result = Sourced(value=self.at(path), source=source)
        if file is not None:
            result["file"] = file
        return result


def _defaults(schema: Mapping[str, Any], path: Path_ = ()) -> Iterator[tuple[Path_, Any]]:
    if "default" in schema:
        yield path, schema["default"]
    for name, sub in schema.get("properties", {}).items():
        yield from _defaults(sub, (*path, name))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


class Config:
    """Layers of one project merged over the defaults of enabled owners."""

    def __init__(self, project: Project, registry: Registry, env: Mapping[str, str] = os.environ,
                 texts: Mapping[Path, str] | None = None, mode: InstallMode | None = None) -> None:
        self.project = project
        self.registry = registry
        self.mode: InstallMode = mode or ("local" if project.is_local() else "project")
        self.problems: list[str] = []
        self.violations: list[str] = []
        self.values = Values()
        self.entries: list[Entry] = []
        self.enabled: dict[str, Module] = {}
        self._env = env
        self._texts = texts or {}
        self._schemas = registry.release.schemas
        self._schema = self._schemas.resolve(":config", "config")[0]
        self._core = [name for name in self._schema["properties"] if name != "secrets"]
        files: list[tuple[ValueSource, Path]] = [
            ("project", project.config_file), ("machine", machine.config_file()), ("local", project.local_file)]
        self.layers = [Layer(source, file, self._read(file)) for source, file in files]
        if self.problems:
            return
        for path, value in _defaults(self._schema):
            self.values.put(path, value, "default")
        for layer in self.layers:
            self._check_layer(layer)
            for name in self._core:
                if name in layer.data:
                    self.values.put((name,), layer.data[name], layer.source, str(layer.file))
            if layer.source == "project":
                self._team = copy.deepcopy(self.values)
        self._add_modules()

    def _read(self, file: Path) -> dict[str, Any]:
        try:
            text = self._texts[file] if file in self._texts else file.read_text(encoding="utf-8")
            data = yaml.load(text)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            self.problems.append(f"{file}: {error}")
            return {}
        if data is None:
            return {}
        found = self._schemas.check(data, "config")
        if isinstance(data, dict) and "schema" not in data:
            found.append(("schema", "is required"))
        self.problems += [f"{file}: {describe([item])}" for item in found]
        return data if isinstance(data, dict) else {}

    # --- правила слоев ---

    def _restricted(self, layer: Layer) -> bool:
        return self.mode == "project" and layer.source != "project"

    def _violation(self, layer: Layer, path: Path_, why: str) -> None:
        self.violations.append(f"{layer.file}: {'.'.join(path)} {why}")

    def _marks(self, value: Any, schema: Mapping[str, Any], path: Path_ = ()) -> Iterator[tuple[Path_, Any, str]]:
        """Finds values under schema nodes that carry x-layer."""
        if "$ref" in schema:
            schema = {**self._schemas.resolve(schema["$ref"], "config")[0], **schema}
        mark = schema.get("x-layer")
        if mark:
            yield path, value, mark
        elif isinstance(value, dict):
            for key, item in value.items():
                for sub in member_schemas(schema, key):
                    yield from self._marks(item, sub, (*path, key))

    def _check_layer(self, layer: Layer) -> None:
        core = {name: value for name, value in layer.data.items() if name in self._core or name == "secrets"}
        for path, value, mark in self._marks(core, self._schema):
            if mark == "machine" and layer.source != "machine":
                self._violation(layer, path, f"may be set only in {machine.config_file()}")
            elif not self._restricted(layer):
                continue
            elif mark == "project":
                self._violation(layer, path, "may be set only in .ah/config.yaml")
            elif mark == "stricter" and path == ("checks",):
                self._check_gates(layer, value)
            elif mark == "stricter":
                self._check_limits(layer, path, value)
        for name, settings in layer.data.get("workflows", {}).items():
            if not self._restricted(layer):
                break
            for key in _MERGE_INPUTS & settings.get("inputs", {}).keys():
                self._violation(layer, ("workflows", name, "inputs", key), "may be set only in .ah/config.yaml")
            if "settings" in settings and name in self.registry.workflow_dirs:
                try:
                    declared = self.registry.workflow(name).settings
                except Refusal:
                    continue  # непригодный workflow называет проверка doctor core/config
                for key in settings["settings"]:
                    if declared.get(key, {}).get("layer") == "project":
                        self._violation(layer, ("workflows", name, "settings", key),
                                        "may be set only in .ah/config.yaml")

    def _check_limits(self, layer: Layer, path: Path_, value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                self._check_limits(layer, (*path, key), item)
            return
        base = self._team.at(path)
        if isinstance(base, int) and isinstance(value, int) and value > base:
            self._violation(layer, path, f"is weaker than {base}")

    def _check_gates(self, layer: Layer, checks: Mapping[str, Any]) -> None:
        set_before = self.layers[0].data.get("checks", {})
        for gate, entry in checks.items():
            if gate in set_before and entry == set_before[gate]:
                continue
            if entry == "off":
                self._violation(layer, ("checks", gate), "may be turned off only in .ah/config.yaml")
            elif gate in set_before:
                self._violation(layer, ("checks", gate), "is set by the project and may be changed only there")
            elif (owner := gate.partition("/")[0]) in self.registry.workflow_dirs or \
                    owner != "project" and gate in self.acceptance_gates():
                self._violation(layer, ("checks", gate), "is an acceptance gate of a workflow and may be changed only "
                                                         "in .ah/config.yaml")

    def steps(self) -> Iterator[Mapping[str, Any]]:
        """Iterates over steps of valid workflows and steps the project inserts into them."""
        for workflow in self.registry.valid_workflows():
            yield from workflow.data["steps"]
        for section in (self.values.at(("workflows",)) or {}).values():
            for part in ("before", "after"):
                for inserted in section.get(part, {}).values():
                    yield from inserted

    def acceptance_gates(self) -> list[str]:
        """Returns ids of gates that accept agent steps."""
        names = [item if isinstance(item, str) else item["gate"] for step in self.steps()
                 for item in step.get("acceptance", [])]
        return [name for name in dict.fromkeys(names) if name != "checks"]

    # --- модули и расширения ---

    def _add_modules(self) -> None:
        for name in dict.fromkeys(name for layer in self.layers for name in layer.data):
            if name in self._core or name == "secrets":
                continue
            module = self.registry.release.modules.get(name)
            if module is None:
                self.problems.append(f"unknown section {name}")
                continue
            sections = [(layer, layer.data[name]) for layer in self.layers if name in layer.data]
            for layer, section in sections:
                if self._restricted(layer) and module.data.get("layer") == "project":
                    self._violation(layer, (name,), "may be set only in .ah/config.yaml")
            self.enabled[name] = module
            self._add_module(module, sections)

    def _add_module(self, module: Module, sections: list[tuple[Layer, Any]]) -> None:
        table: dict[Path_, Entry] = {}
        plain: list[tuple[Layer, dict[str, Any]]] = []  # раздел без use и path
        for layer, section in sections:
            items: list[tuple[str | None, Any]]
            named = False
            if isinstance(section, dict) and not {"use", "path"} & section.keys():
                named = bool(section) and not module.is_map and all(
                    isinstance(item, dict) and {"use", "path"} & item.keys() for item in section.values())
                if not named:
                    plain.append((layer, section))
                    continue
                items = list(section.items())
            else:
                items = [(None, item) for item in (section if isinstance(section, list) else [section])]
            before = dict(table)
            if not named and module.id != AGENTS:
                table.clear()
            for index, entry in enumerate(self._entries(module, layer, items)):
                key = entry.prefix or ((entry.extension.id,) if module.single or module.id == AGENTS else (str(index),))
                old = before.get(key)
                if old and old.extension.id == entry.extension.id and (key != (str(index),)):
                    entry.parts[:0] = old.parts
                table[key] = entry
        self._place(module, list(table.values()), plain)

    def _entries(self, module: Module, layer: Layer, items: list[tuple[str | None, Any]]) -> list[Entry]:
        found = []
        for name, item in items:
            data = {"use": item} if isinstance(item, str) else dict(item)
            use, path = data.pop("use", None), data.pop("path", None)
            try:
                if path is not None:
                    extension = self.registry.custom(self.project.root / Path(path).expanduser())
                    if extension.module is not module:
                        raise Refusal(INVALID, f"{extension.id} is not an extension of {module.id}")
                elif use is not None:
                    extension = self.registry.extension(module, use)
                else:
                    raise Refusal(INVALID, f"{module.id}: an entry needs use or path")
            except Refusal as refusal:
                if refusal.code != INVALID:
                    raise
                self.problems.append(str(refusal))
                continue
            found.append(Entry(extension, [(layer, data)], (module.id, name) if name else ()))
        return found

    def _place(self, module: Module, entries: list[Entry], plain: list[tuple[Layer, dict[str, Any]]]) -> None:
        head = (module.id,)
        if not entries or not module.single:
            self.values.put(head, {}, "default")
            if not entries:
                self._put_defaults(head, module)
        if module.is_map:
            self._place_map(module, plain, entries)
        elif module.single and entries:
            entries[0].parts += plain
            entries[0].parts.sort(key=lambda part: self.layers.index(part[0]))
        elif plain:
            for layer, section in plain:
                self._set(head, section, layer, [module], module.id)
        for index, entry in enumerate(entries):
            if not entry.prefix:
                twins = sum(e.extension.name == entry.extension.name for e in entries[:index])
                name = entry.extension.name + (f"#{twins + 1}" if twins else "")
                entry.prefix = head if module.single and index == 0 else (*head, name)
            self._put_defaults(entry.prefix, module)
            self._put_defaults(entry.prefix, entry.extension)
            self.values.put((*entry.prefix, "use"), entry.extension.name, entry.parts[0][0].source,
                            str(entry.parts[0][0].file))
            for layer, data in entry.parts:
                self._set(entry.prefix, data, layer, [entry.extension, module], entry.extension.id)
            self._put_secrets(entry)
        self.entries += entries

    def _place_map(self, module: Module, plain: list[tuple[Layer, dict[str, Any]]], entries: list[Entry]) -> None:
        """Places a section whose keys the project names; list values name extensions of the module."""
        setting = module.settings["*"]
        for key, value in (setting.get("default") or {}).items():
            self.values.put((module.id, key), value, "default")
        for layer, section in plain:
            for key, value in section.items():
                # Настройки расширения такого раздела лежат под его именем: <модуль>.<расширение>.<настройка>.
                if setting["type"] == "list[string]" and isinstance(value, dict):
                    for entry in self._entries(module, layer, [(None, {"use": key, **value})]):
                        old = next((old for old in entries if old.extension.id == entry.extension.id), None)
                        if old:
                            old.parts += entry.parts
                        else:
                            entries.append(entry)
                    continue
                self._check_type((module.id, key), value, setting, module, layer)
                self.values.put((module.id, key), value, layer.source, str(layer.file))
        if setting["type"] != "list[string]":
            return
        used = {str(name): self.values.origin.get((module.id, key), ("default", None)) for key, names
                in (self.values.at((module.id,)) or {}).items() if isinstance(names, list) for name in names}
        for name, (source, _) in used.items():
            if any(entry.extension.name == name for entry in entries):
                continue
            layer = next((layer for layer in self.layers if layer.source == source), self.layers[0])
            entries += self._entries(module, layer, [(None, name)])

    def _put_defaults(self, prefix: Path_, owner: Owner) -> None:
        for name, setting in owner.settings.items():
            if name != "*" and setting.get("default") is not None:
                self.values.put((*prefix, name), setting["default"], "default")

    def _set(self, prefix: Path_, data: Mapping[str, Any], layer: Layer, owners: list[Any], shown: str) -> None:
        for name, value in data.items():
            owner = next((owner for owner in owners if name in owner.settings), None)
            path = (*prefix, name)
            if owner is None:
                self.problems.append(f"{layer.file}: {'.'.join(path)} is not a setting of {shown}")
                continue
            setting = owner.settings[name]
            if setting.get("secret"):
                self._violation(layer, path, f"is a secret. Remove it and run: ah config set {'.'.join(path)}")
                continue
            if self._restricted(layer) and setting.get("layer") == "project":
                self._violation(layer, path, "may be set only in .ah/config.yaml")
            self._check_type(path, value, setting, owners[-1], layer)
            self.values.put(path, value, layer.source, str(layer.file))

    def _check_type(self, path: Path_, value: Any, setting: Mapping[str, Any], module: Module, layer: Layer) -> None:
        text = problem(value, short(setting["type"], module.id), ".".join(path))
        if text is None and setting["type"] == "map" and "schema" in setting:
            hint = short(setting["schema"], module.id)
            text = problem(value, hint, ".".join(path))
            # Настройка map бывает одним значением типа или словарем таких значений: triggers по именам строк.
            if text and not module.is_map and value and all(isinstance(item, dict) for item in value.values()):
                text = next((found for key, item in value.items() if (found := problem(item, hint, ".".join((*path, key))))),
                            None)
        if text:
            self.problems.append(f"{layer.file}: {text}")

    # --- секреты ---

    def _secret(self, env: str) -> tuple[str, ValueSource, str | None] | None:
        if self._env.get(env):
            return self._env[env], "env", None
        secrets = self._machine_secrets()
        own = secrets.get("projects", {}).get(str(self.project.root), {})
        value = own.get(env) or secrets.get(env)
        return (value, "machine", str(machine.config_file())) if value else None

    def _machine_secrets(self) -> dict[str, Any]:
        found: dict[str, Any] = self.layer("machine").get("secrets", {})
        return found

    def secret_path(self, env: str) -> Path_:
        """Returns the key path of a secret in the machine file: the one of the project if it is already there."""
        own = ("projects", str(self.project.root))
        found = self._machine_secrets().get(own[0], {}).get(own[1], {})
        return ("secrets", *own, env) if env in found else ("secrets", env)

    def _put_secrets(self, entry: Entry) -> None:
        for name, setting in entry.extension.settings.items():
            found = self._secret(setting["env"]) if setting.get("secret") and "env" in setting else None
            if found:
                self.values.put((*entry.prefix, name), *found)

    def secret_paths(self) -> dict[Path_, Mapping[str, Any]]:
        """Returns declared secret settings of enabled extensions by their path."""
        return {(*entry.prefix, name): setting for entry in self.entries
                for name, setting in entry.extension.settings.items() if setting.get("secret")}

    def secret_values(self) -> set[str]:
        """Returns every secret value known on the machine, also from a section that fails the schema."""
        found = set(_strings(self.layer("machine").get("secrets")))
        found |= {str(value) for path in self.secret_paths() if (value := self.values.at(path))}
        return found - {""}

    # --- чтение ---

    def layer(self, source: ValueSource) -> dict[str, Any]:
        """Returns the content of a config file."""
        return next(layer.data for layer in self.layers if layer.source == source)

    def checks(self) -> dict[str, Any]:
        """Returns checks entries of all layers by gate."""
        return self.values.at(("checks",)) or {}

    def active(self, module: str) -> Module | None:
        """Returns an enabled module that works in the install mode."""
        found = self.enabled.get(module)
        return found if found and found.works_in(self.mode) else None

    def with_workflows(self) -> "Config":
        """Adds declared defaults of workflow inputs and settings below the values of the layers."""
        for owner in self.registry.workflows():
            for name, declared in owner.data.get("inputs", {}).items():
                if isinstance(declared, dict):
                    self._fill(("workflows", owner.id, "inputs", name), declared.get("default"))
            for name, setting in owner.settings.items():
                self._fill(("workflows", owner.id, "settings", name), setting.get("default"))
        return self

    def _fill(self, path: Path_, default: Any) -> None:
        """Puts a default below the values that are already set."""
        value = self.values.at(path)
        if isinstance(default, dict) and default and (value is None or isinstance(value, dict)):
            for name, item in default.items():
                self._fill((*path, name), item)
        elif value is None and default is not None:
            self.values.put(path, default, "default")

    def require_valid(self) -> "Config":
        """Refuses a config with problems or with values in a wrong layer."""
        found = [*self.problems, *self.violations]
        if found:
            raise Refusal(INVALID, found[0] + (f" (and {len(found) - 1} more, see ah doctor)" if found[1:] else ""))
        return self

    def of(self, module: str) -> list[Extension]:
        """Returns enabled extensions of a module in config order."""
        return [entry.extension for entry in self.entries if entry.extension.module.id == module]

    def entry(self, owner: str) -> Entry | None:
        return next((entry for entry in self.entries if entry.extension.id == owner), None)

    def settings(self, owner: str) -> dict[str, Any]:
        """Returns the settings of an enabled module, extension or workflow; secrets only for their extension."""
        entry = self.entry(owner)
        if entry:
            found: dict[str, Any] = {name: value for name, value in self.values.at(entry.prefix).items()
                                     if name in entry.extension.settings or name in entry.extension.module.settings}
            return found
        if owner in self.enabled:
            return self._module_settings(self.enabled[owner])
        if owner in self.registry.workflow_dirs:
            return self.with_workflows().values.at(("workflows", owner, "settings")) or {}
        raise Refusal(INVALID, f"{owner} is not enabled in the config")

    def _module_settings(self, module: Module) -> dict[str, Any]:
        section: dict[str, Any] = self.values.at((module.id,)) or {}
        if module.is_map:
            return {name: value for name, value in section.items() if name not in {e.name for e in self.of(module.id)}}
        found = {name: setting["default"] for name, setting in module.settings.items() if "default" in setting}
        found |= {name: value for name, value in section.items() if name in module.settings}
        if not module.single:
            for entry in self.entries:
                if entry.extension.module is module:
                    found |= {name: value for _, part in entry.parts for name, value in part.items()
                              if name in module.settings}
        return found

    def missing(self, owner: Owner, prefix: Path_ | None = None) -> list[str]:
        """Returns names of required settings without a value, by default in the first section of the owner."""
        if prefix is None:
            entry = self.entry(owner.id)
            prefix = entry.prefix if entry else (owner.id,)
        return [name for name, setting in owner.settings.items()
                if setting.get("required") and self.values.at((*prefix, name)) is None]

    def sourced(self, key: str) -> Sourced:
        """Returns the value at a dotted key with its source; an unset key gives null. Secrets are hidden."""
        if key.split(".")[0] == "workflows":
            self.with_workflows()
        path = self.values.find(key)
        return self._shown(path) if path else Sourced(value=None, source="default")

    def effective(self) -> dict[str, Sourced]:
        """Returns every leaf value by its dotted key; secrets are hidden."""
        return {".".join(path): self._shown(path) for path in self.values.origin}

    def _shown(self, path: Path_) -> Sourced:
        found = self.values.sourced(path)
        found["value"] = self._hidden(found["value"], path, set(self.secret_paths()))
        return found

    def _hidden(self, value: Any, path: Path_, secrets: set[Path_]) -> Any:
        if path in secrets:
            return HIDDEN
        if path == ("mirror",):
            return machine.without_login(value)
        if isinstance(value, dict):
            return {name: self._hidden(item, (*path, name), secrets) for name, item in value.items()}
        return value
