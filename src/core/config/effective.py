"""Effective config: owner defaults, three layers, secrets and the source of each value."""

import copy
import os
from collections.abc import Container, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, NamedTuple

from ..api.types import InstallMode, Sourced, ValueSource
from ..lib import yaml
from ..lib.json_schema import describe, member_schemas
from ..lib.mask import HIDDEN
from ..lib.refusal import INVALID, Refusal
from ..messages import msg
from ..registry.declarations import Extension, Module, Owner, Registry
from ..registry.typecheck import problem, short
from . import machine
from .project import Project

_Path = tuple[str, ...]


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
    prefix: _Path = ()


@dataclass
class Values:
    """Tree of effective values with the origin of each leaf."""

    tree: dict[str, Any] = field(default_factory=dict)
    origin: dict[_Path, tuple[ValueSource, str | None]] = field(default_factory=dict)

    # Объект сливается по ключам, остальное заменяет прежнее значение.
    def put(self, path: _Path, value: Any, source: ValueSource, file: str | None = None) -> None:
        """Sets a value."""
        node = self.tree
        for depth, name in enumerate(path[:-1]):
            self.origin.pop(path[:depth + 1], None)
            child = node.get(name)
            node[name] = node = child if isinstance(child, dict) else {}
        old = node.get(path[-1])
        # Пустой словарь слоя ничего не меняет: иначе checks: {} личного слоя снял бы гейты проекта.
        if isinstance(value, dict) and (value or isinstance(old, dict)):
            if not isinstance(old, dict):
                self._drop(path)
                node[path[-1]] = {}
            for key, item in value.items():
                self.put((*path, str(key)), item, source, file)
            return
        self._drop(path)
        node[path[-1]] = value
        self.origin[path] = (source, file)

    def find(self, key: str) -> _Path | None:
        """Splits a dotted key by the keys of the tree, which may have dots themselves."""
        def walk(node: Any, rest: str, path: _Path) -> _Path | None:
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

    def at(self, path: _Path) -> Any:
        return _at(self.tree, path)

    def _drop(self, path: _Path) -> None:
        """Forgets the origin of a value and of everything inside it."""
        for known in [known for known in self.origin if known[:len(path)] == path]:
            del self.origin[known]

    # Источник объекта - последний слой, который что-то в нем задал.
    def _sourced(self, path: _Path) -> Sourced:
        """Returns a value with its source."""
        found = [origin for known, origin in self.origin.items() if known[:len(path)] == path]
        order = list(ValueSource.__args__)  # type: ignore[attr-defined]
        source, file = max(found, key=lambda item: order.index(item[0]), default=("default", None))
        result = Sourced(value=self.at(path), source=source)
        if file is not None:
            result["file"] = file
        return result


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
        self._own = [name for name in self._schema["properties"] if name != "secrets"]
        files: list[tuple[ValueSource, Path]] = [
            ("project", project.config_file), ("machine", machine.config_file()), ("local", project.local_file)]
        self.layers = [Layer(source, file, self._read(file)) for source, file in files]
        if self.problems:
            return
        for path, value in _defaults(self._schema):
            self.values.put(path, value, "default")
        for layer in self.layers:
            self._check_layer(layer)
            for name in self._own:
                if name in layer.data:
                    self.values.put((name,), layer.data[name], layer.source, str(layer.file))
            if layer.source == "project":
                self._team = copy.deepcopy(self.values)
        self._add_modules()

    # --- владельцы частей ---

    @cached_property
    def owners(self) -> dict[str, Owner]:
        """Owners that parts of the kit find themselves, by id."""
        return self.registry.owners(self.values.tree)

    # Остальных называет core/config.
    def sound_owners(self, names: Container[str] | None = None) -> Iterator[Owner]:
        """Iterates over owners of parts with a usable declaration."""
        for name, owner in self.owners.items():
            if names is None or name in names:
                try:
                    owner.data
                except Refusal:
                    continue
                yield owner

    def always(self) -> list[str]:
        """Returns ids of gates that work without a checks entry."""
        return list(dict.fromkeys(gate for owner in self.sound_owners() for gate in owner.data["always"]))

    # --- секреты ---

    # Путь раздела проекта - только если секрет в нем уже есть.
    def secret_path(self, env: str) -> _Path:
        """Returns the key path of a secret in the machine file."""
        own = ("projects", str(self.project.root))
        found = self._machine_secrets().get(own[0], {}).get(own[1], {})
        return ("secrets", *own, env) if env in found else ("secrets", env)

    def secret_paths(self) -> dict[_Path, Mapping[str, Any]]:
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

    def with_owners(self, names: Container[str] | None = None) -> "Config":
        """Adds defaults that owners of parts declare below the values of the layers."""
        for name, owner in self.owners.items():
            if names is None or name in names:
                for key, setting in owner.data["config"].items():
                    self._fill(tuple(key.split(".")), setting.get("default"))
        return self

    def require_valid(self) -> "Config":
        """Refuses a config with problems or with values in a wrong layer."""
        found = [*self.problems, *self.violations]
        if found:
            raise Refusal(INVALID, msg("more_problems", found[0], len(found) - 1) if found[1:] else found[0])
        return self

    def of(self, module: str) -> list[Extension]:
        """Returns enabled extensions of a module in config order."""
        return [entry.extension for entry in self.entries if entry.extension.module.id == module]

    def required_modules(self) -> Iterator[str]:
        """Names required slots without an extension and counts outside of the limits."""
        for module in self.registry.release.modules.values():
            limits = module.data["extensions"]
            count = len(self.of(module.id))
            least = limits["min"] if module.data.get("required") or module.id in self.enabled else 0
            if count < least:
                yield msg("module_needs_extension", module.id, module.id)
            if module.limit is not None and count > module.limit:
                yield msg("module_extension_limit", module.id, count, module.limit)

    def entry(self, owner: str) -> Entry | None:
        return next((entry for entry in self.entries if entry.extension.id == owner), None)

    def owner(self, name: str) -> Owner | None:
        """Returns the owner that works under an id."""
        entry = self.entry(name)
        return entry.extension if entry else self.enabled.get(name) or self.owners.get(name)

    def has(self, owner: Owner) -> bool:
        """Tells whether the config enables a module or an extension."""
        return owner.id in self.enabled or self.entry(owner.id) is not None

    # Секреты получает только их расширение.
    def settings(self, owner: str) -> dict[str, Any]:
        """Returns the settings of an enabled module or extension."""
        entry = self.entry(owner)
        if entry:
            found: dict[str, Any] = {name: value for name, value in self.values.at(entry.prefix).items()
                                     if name in entry.extension.settings or name in entry.extension.module.settings}
            return found
        if owner in self.enabled:
            return self._module_settings(self.enabled[owner])
        raise Refusal(INVALID, msg("owner_not_enabled", owner))

    def missing(self, owner: Owner, prefix: _Path | None = None) -> list[str]:
        """Returns names of required settings without a value, by default in any section of the owner."""
        sections = [prefix] if prefix is not None else [
            entry.prefix for entry in self.entries if owner in (entry.extension, entry.extension.module)] or [(owner.id,)]
        return [name for name, setting in owner.settings.items()
                if setting.get("required") and any(self.values.at((*section, name)) is None for section in sections)]

    # Ключ без значения дает null, секрет скрыт.
    def sourced(self, key: str) -> Sourced:
        """Returns the value at a dotted key with its source."""
        path = self.values.find(key)
        section, *names = key.split(".")
        # Объявления владельцев частей разбираются долго, готовому значению настройки они не нужны.
        if section in self._own and (path is None or isinstance(self.values.at(path), dict)):
            path = self.with_owners(names[:1] or None).values.find(key)
        return self._shown(path) if path else Sourced(value=None, source="default")

    def effective(self) -> dict[str, Sourced]:
        """Returns every leaf value by its dotted key."""
        return {".".join(path): self._shown(path) for path in self.values.origin}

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
            found.append(("schema", msg("is_required")))
        self.problems += [f"{file}: {describe([item])}" for item in found]
        return data if isinstance(data, dict) else {}

    # --- правила слоев ---

    def _restricted(self, layer: Layer) -> bool:
        return self.mode == "project" and layer.source != "project"

    def _violation(self, layer: Layer, path: _Path, why: str) -> None:
        self.violations.append(f"{layer.file}: {'.'.join(path)} {why}")

    def _marks(self, value: Any, schema: Mapping[str, Any], path: _Path = ()) -> Iterator[tuple[_Path, Any, str]]:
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
        core = {name: value for name, value in layer.data.items() if name in self._own or name == "secrets"}
        for path, value, mark in self._marks(core, self._schema):
            if mark == "machine" and layer.source != "machine":
                self._violation(layer, path, msg("only_machine", machine.config_file()))
            elif not self._restricted(layer):
                continue
            elif mark == "project":
                self._violation(layer, path, msg("only_project"))
            elif mark == "stricter" and path == ("checks",):
                self._check_gates(layer, value)
            elif mark == "stricter":
                self._check_limits(layer, path, value)
        if self._restricted(layer):
            named = {name for section in core.values() if isinstance(section, dict) for name in section}
            for owner in self.sound_owners(named):
                for key, setting in owner.data["config"].items():
                    path = tuple(key.split("."))
                    if setting.get("layer") == "project" and _at(layer.data, path) is not None:
                        self._violation(layer, path, msg("only_project"))

    def _check_limits(self, layer: Layer, path: _Path, value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                self._check_limits(layer, (*path, key), item)
            return
        base = self._team.at(path)
        if isinstance(base, int) and isinstance(value, int) and value > base:
            self._violation(layer, path, msg("weaker", base))

    def _check_gates(self, layer: Layer, checks: Mapping[str, Any]) -> None:
        set_before = self.layers[0].data.get("checks", {})
        for gate, entry in checks.items():
            if gate in set_before and entry == set_before[gate]:
                continue
            if entry == "off":
                self._violation(layer, ("checks", gate), msg("off_only_project"))
            elif gate in set_before:
                self._violation(layer, ("checks", gate), msg("set_by_project"))
            elif (owner := gate.partition("/")[0]) in self.owners or \
                    owner != "project" and gate in self.always():
                self._violation(layer, ("checks", gate), msg("always_only_project"))

    # --- модули и расширения ---

    def _add_modules(self) -> None:
        for name in dict.fromkeys(name for layer in self.layers for name in layer.data):
            if name in self._own or name == "secrets":
                continue
            module = self.registry.release.modules.get(name)
            if module is None:
                self.problems.append(msg("section_unknown", name))
                continue
            sections = [(layer, layer.data[name]) for layer in self.layers if name in layer.data]
            for layer, section in sections:
                if self._restricted(layer) and module.data.get("layer") == "project":
                    self._violation(layer, (name,), msg("only_project"))
            self.enabled[name] = module
            if module.is_map and module.settings["*"]["type"] == "map":
                self._add_records(module, sections)
            else:
                self._add_module(module, sections)

    # Расширения стоят здесь рядом с записями проекта, а под именем остается то, что записал последний слой.
    def _add_records(self, module: Module, sections: list[tuple[Layer, Any]]) -> None:
        """Adds a section whose keys name both extensions and records of the project."""
        entries: dict[str, Entry] = {}
        records: dict[str, list[tuple[Layer, dict[str, Any]]]] = {}
        for layer, section in sections:
            items: list[tuple[str | None, Any]]
            if isinstance(section, dict) and not {"use", "path"} & section.keys():
                items = list(section.items())
            else:
                items = [(None, item) for item in (section if isinstance(section, list) else [section])]
                entries.clear()
            for name, value in items:
                if name is not None and not (isinstance(value, dict) and {"use", "path"} & value.keys()):
                    entries.pop(name, None)
                    records.setdefault(name, []).append((layer, {name: value}))
                    continue
                for entry in self._entries(module, layer, [(name, value)]):
                    key = name or entry.extension.name
                    entry.prefix = (module.id, key)
                    old = entries.get(key)
                    if old and old.extension.id == entry.extension.id:
                        entry.parts[:0] = old.parts
                    entries[key] = entry
                    records.pop(key, None)
        self._place(module, list(entries.values()), [part for parts in records.values() for part in parts])

    def _add_module(self, module: Module, sections: list[tuple[Layer, Any]]) -> None:
        table: dict[_Path, Entry] = {}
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
            if not named and not module.merges:
                table.clear()
            for index, entry in enumerate(self._entries(module, layer, items)):
                key = entry.prefix or ((entry.extension.id,) if module.single or module.merges else (str(index),))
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
                        raise Refusal(INVALID, msg("extension_other_module", extension.id, module.id))
                elif use is not None:
                    extension = self.registry.extension(module, use)
                else:
                    raise Refusal(INVALID, msg("entry_without_use", module.id))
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

    # Значения-списки называют расширения модуля.
    def _place_map(self, module: Module, plain: list[tuple[Layer, dict[str, Any]]], entries: list[Entry]) -> None:
        """Places a section whose keys the project names."""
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

    def _put_defaults(self, prefix: _Path, owner: Owner) -> None:
        for name, setting in owner.settings.items():
            if name != "*" and setting.get("default") is not None:
                self.values.put((*prefix, name), setting["default"], "default")

    def _set(self, prefix: _Path, data: Mapping[str, Any], layer: Layer, owners: list[Any], shown: str) -> None:
        for name, value in data.items():
            owner = next((owner for owner in owners if name in owner.settings), None)
            path = (*prefix, name)
            if owner is None:
                self.problems.append(msg("setting_unknown", layer.file, ".".join(path), shown))
                continue
            setting = owner.settings[name]
            if setting.get("secret"):
                self._violation(layer, path, msg("secret_in_layer", ".".join(path)))
                continue
            if self._restricted(layer) and setting.get("layer") == "project":
                self._violation(layer, path, msg("only_project"))
            self._check_type(path, value, setting, owners[-1], layer)
            self.values.put(path, value, layer.source, str(layer.file))

    def _check_type(self, path: _Path, value: Any, setting: Mapping[str, Any], module: Module, layer: Layer) -> None:
        text = problem(value, short(setting["type"], module.id), ".".join(path))
        if text is None and setting["type"] == "map" and "schema" in setting:
            hint = short(setting["schema"], module.id)
            text = problem(value, hint, ".".join(path))
            # Настройка map бывает одним значением типа или словарем таких значений по именам.
            if text and not module.is_map and value and all(isinstance(item, dict) for item in value.values()):
                text = next((found for key, item in value.items()
                             if (found := problem(item, hint, ".".join((*path, key))))), None)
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

    def _put_secrets(self, entry: Entry) -> None:
        for name, setting in entry.extension.settings.items():
            found = self._secret(setting["env"]) if setting.get("secret") and "env" in setting else None
            if found:
                self.values.put((*entry.prefix, name), *found)

    # --- чтение ---

    def _fill(self, path: _Path, default: Any) -> None:
        """Puts a default below the values that are already set."""
        value = self.values.at(path)
        if isinstance(default, dict) and default and (value is None or isinstance(value, dict)):
            for name, item in default.items():
                self._fill((*path, name), item)
        elif value is None and default is not None:
            self.values.put(path, default, "default")

    def _module_settings(self, module: Module) -> dict[str, Any]:
        section: dict[str, Any] = self.values.at((module.id,)) or {}
        if module.is_map:
            own = {entry.prefix[-1] for entry in self.entries if entry.extension.module is module}
            return {name: value for name, value in section.items() if name not in own}
        found = {name: setting["default"] for name, setting in module.settings.items() if "default" in setting}
        found |= {name: value for name, value in section.items() if name in module.settings}
        if not module.single:
            for entry in self.entries:
                if entry.extension.module is module:
                    found |= {name: value for _, part in entry.parts for name, value in part.items()
                              if name in module.settings}
        return found

    def _shown(self, path: _Path) -> Sourced:
        found = self.values._sourced(path)
        found["value"] = self._hidden(found["value"], path, set(self.secret_paths()))
        return found

    def _hidden(self, value: Any, path: _Path, secrets: set[_Path]) -> Any:
        if path in secrets:
            return HIDDEN
        if path == ("mirror",):
            return machine.without_login(value)
        if isinstance(value, dict):
            return {name: self._hidden(item, (*path, name), secrets) for name, item in value.items()}
        return value


def _at(tree: Any, path: _Path) -> Any:
    for name in path:
        if not isinstance(tree, dict) or name not in tree:
            return None
        tree = tree[name]
    return tree


def _defaults(schema: Mapping[str, Any], path: _Path = ()) -> Iterator[tuple[_Path, Any]]:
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
