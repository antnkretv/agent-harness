from __future__ import annotations

import copy
import json
import os

STACK = "stack"
SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schemas")


def module_on(entry: object) -> bool:
    return isinstance(entry, dict) and "off" not in entry


def _modules(project: dict) -> dict:
    found = project.get("modules") if isinstance(project, dict) else None
    return found if isinstance(found, dict) else {}


def _extensions(entry: object) -> dict:
    found = entry.get("extensions") if module_on(entry) else None
    return {name: value for name, value in found.items() if module_on(value)} if isinstance(found, dict) else {}


def app_stacks(project: dict) -> list[str]:
    apps = project.get("apps") if isinstance(project, dict) and isinstance(project.get("apps"), list) else []
    return list(dict.fromkeys(app["stack"] for app in apps if isinstance(app, dict) and isinstance(app.get("stack"), str)))


def enabled(project: dict) -> frozenset[str]:
    paths = {"core"}
    for name, entry in _modules(project).items():
        if name == STACK or not module_on(entry):
            continue
        paths.add(name)
        paths.update(f"{name}/{extension}" for extension in _extensions(entry))
    stacks = app_stacks(project)
    if stacks:
        paths.add(STACK)
        paths.update(f"{STACK}/{stack}" for stack in stacks)
    return frozenset(paths)


def _setting_defaults(spec: dict, paths: frozenset[str]) -> dict:
    return {key: copy.deepcopy(meta["default"]) for key, meta in (spec.get("settings") or {}).items()
            if isinstance(meta, dict) and "default" in meta
            and all(required in paths for required in meta.get("requires", []))}


def _merged(default, value):
    if isinstance(default, dict) and isinstance(value, dict):
        return {**{key: copy.deepcopy(item) for key, item in default.items() if key not in value},
                **{key: _merged(default.get(key), item) for key, item in value.items()}}
    return copy.deepcopy(value)


def _pruned(default, value):
    if isinstance(default, dict) and isinstance(value, dict):
        left = {}
        for key, item in value.items():
            if key not in default:
                left[key] = item
            elif item != default[key]:
                rest = _pruned(default[key], item)
                if rest not in ({}, None) or not isinstance(item, dict):
                    left[key] = rest
        return left
    return None if value == default else value


def _covered(item, default: list) -> bool:
    return item in default or isinstance(item, str) and any(
        isinstance(prefix, str) and prefix.endswith("/") and prefix != "/" and item.startswith(prefix) for prefix in default)


def _union(default: list, value: list) -> list:
    return [*default, *(item for item in value if item not in default)]


def _holder_settings(holder: dict, defaults: dict) -> None:
    given = holder.get("settings") if isinstance(holder.get("settings"), dict) else {}
    if defaults or given:
        holder["settings"] = _merged(defaults, given)


def effective(project: dict, catalog: dict) -> dict:
    data = copy.deepcopy(project) if isinstance(project, dict) else {}
    docs = catalog.get("docs") or {}
    own = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    found = _merged(docs.get("defaults") or {}, {key: value for key, value in own.items() if key not in docs.get("paths", [])})
    for key in docs.get("paths", []):
        value = own.get(key)
        found[key] = _union(list((docs.get("defaults") or {}).get(key, [])), value if isinstance(value, list) else [])
    if found:
        data["docs"] = found
    specs = catalog.get("modules") or {}
    modules = _modules(data)
    stack = modules.get(STACK) if isinstance(modules.get(STACK), dict) else {}
    given = stack.get("extensions") if isinstance(stack.get("extensions"), dict) else {}
    known = (specs.get(STACK) or {}).get("extensions") or {}
    stacks = {name: copy.deepcopy(given.get(name) if isinstance(given.get(name), dict) else {})
              for name in app_stacks(data) if name in known}
    entry = {STACK: {"extensions": stacks}} if stacks else {}
    modules = {**entry, **modules, **entry} if STACK in modules else {**entry, **modules}
    data["modules"] = modules = {name: value for name, value in modules.items() if name != STACK or stacks}
    paths = enabled(data)
    for name, entry in modules.items():
        spec = specs.get(name) or {}
        if not module_on(entry) or not spec:
            continue
        _holder_settings(entry, _setting_defaults(spec, paths))
        for extension, holder in _extensions(entry).items():
            _holder_settings(holder, _setting_defaults((spec.get("extensions") or {}).get(extension) or {}, paths))
    return data


def stripped(project: dict, catalog: dict) -> dict:
    data = copy.deepcopy(project) if isinstance(project, dict) else {}
    docs = catalog.get("docs") or {}
    if isinstance(data.get("docs"), dict):
        defaults = docs.get("defaults") or {}
        own = {}
        for key, value in data["docs"].items():
            if key in docs.get("paths", []) and isinstance(value, list):
                kept = [item for item in value if not _covered(item, defaults.get(key, []))]
                if kept:
                    own[key] = kept
            elif key not in defaults or value != defaults[key]:
                own[key] = value
        if own:
            data["docs"] = own
        else:
            del data["docs"]
    paths = enabled(data)
    specs = catalog.get("modules") or {}
    for name, entry in _modules(data).items():
        spec = specs.get(name) or {}
        if not module_on(entry) or not spec:
            continue
        holders = [(entry, spec)] + [(holder, (spec.get("extensions") or {}).get(extension) or {})
                                     for extension, holder in _extensions(entry).items()]
        for holder, owner in holders:
            if isinstance(holder.get("settings"), dict):
                holder["settings"] = _pruned(_setting_defaults(owner, paths), holder["settings"]) or {}
                if not holder["settings"]:
                    del holder["settings"]
        if entry.get("extensions") == {}:
            del entry["extensions"]
    stack = _modules(data).get(STACK)
    if isinstance(stack, dict):
        stack["extensions"] = {name: holder for name, holder in (stack.get("extensions") or {}).items() if holder}
        if not stack["extensions"]:
            del data["modules"][STACK]
    return data


def defaulted(project: dict, catalog: dict) -> list[str]:
    raw = project if isinstance(project, dict) else {}
    found = []
    trimmed = stripped(raw, catalog)

    def walk(before, after, path: str) -> None:
        if isinstance(before, dict):
            for key, value in before.items():
                if not isinstance(after, dict) or key not in after:
                    found.append(f"{path}{key}")
                else:
                    walk(value, after[key], f"{path}{key}.")
        elif isinstance(before, list) and isinstance(after, list) and len(after) < len(before):
            found.append(path.rstrip("."))

    walk(raw, trimmed, "")
    return found


ENV_NAME = "[A-Z][A-Z0-9_]*"
SETTING_SHAPES = ("text", "texts", "number", "records", "choice", "choices", "flag", "object")
CHOICE_SHAPES = ("choice", "choices")


def from_setting(spec: dict) -> dict:
    shape = spec.get("shape")
    if shape == "text":
        literal = {"type": "string", **({"pattern": spec["pattern"]} if spec.get("pattern") else {})}
        if spec.get("required") and "default" not in spec:
            literal["minLength"] = 1
    elif shape == "number":
        literal = {"type": "number", **({"minimum": spec["minimum"]} if "minimum" in spec else {})}
    elif shape == "texts":
        literal = {"type": "array", "items": {"type": "string"}}
        if spec.get("required") and "default" not in spec:
            literal["minItems"] = 1
    elif shape in CHOICE_SHAPES:
        literal = {"enum": list(spec.get("values", []))}
        literal = literal if shape == "choice" else {"type": "array", "items": literal, "uniqueItems": True}
    elif shape == "records":
        fields = spec.get("fields", {})
        literal = {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": list(fields.get("required", [])),
            "properties": {name: {"type": "string"} for name in [*fields.get("required", []), *fields.get("optional", [])]}}}
    elif shape == "object" and "properties" in spec:
        literal = {"type": "object", "additionalProperties": False,
                   "properties": {name: from_setting(inner) for name, inner in spec["properties"].items()}}
    elif shape == "object":
        literal = {"type": "object"}
    elif shape == "flag":
        literal = {"type": "boolean"}
    else:
        literal = {}
    sources = spec.get("sources", ["literal"])
    options = [literal] if "literal" in sources else []
    if "secret" in sources:
        options.append({"type": "object", "additionalProperties": False, "required": ["secret"],
                        "properties": {"secret": {"type": "string", "pattern": ENV_NAME}}})
    if "env" in sources:
        options.append({"type": "object", "additionalProperties": False, "required": ["env"],
                        "properties": {"env": {"type": "string", "pattern": ENV_NAME}, "default": literal}})
    return options[0] if len(options) == 1 else {"anyOf": options}


def _settings_schema(specs: dict) -> dict:
    return {"type": "object", "additionalProperties": False,
            "required": [key for key, meta in specs.items() if meta.get("required") and "default" not in meta],
            "properties": {key: from_setting(meta) for key, meta in specs.items()}}


def _holder_schema(spec: dict, extensions: dict | None) -> dict:
    properties = {"off": {"$ref": "#/$defs/off"}}
    specs = spec.get("settings") or {}
    if specs:
        properties["settings"] = _settings_schema(specs)
    if extensions is not None:
        properties["extensions"] = {"type": "object", "additionalProperties": False, "properties": extensions}
    on = {"required": ["settings"]} if properties.get("settings", {}).get("required") else {}
    return {"type": "object", "additionalProperties": False, "properties": properties,
            "if": {"required": ["off"]},
            "then": {"additionalProperties": False, "properties": {"off": {"$ref": "#/$defs/off"}}}, "else": on}


def manifest_schema(catalog: dict) -> dict:
    with open(os.path.join(SCHEMA, "manifest.json"), encoding="utf-8") as handle:
        schema = json.load(handle)
    with open(os.path.join(SCHEMA, "methodology.json"), encoding="utf-8") as handle:
        shared = json.load(handle)["$defs"]
    rule = copy.deepcopy(shared["rule"])
    del rule["properties"]["id"]
    rule["required"] = [name for name in rule["required"] if name not in ("id", "module")]
    schema["$defs"] = {**shared, **schema["$defs"], "ownRule": rule}
    specs = catalog.get("modules") or {}
    modules = {}
    for name, spec in specs.items():
        extensions = {extension: _holder_schema(meta, None) for extension, meta in (spec.get("extensions") or {}).items()}
        modules[name] = _holder_schema(spec, extensions if extensions else None)
    schema["properties"]["modules"] = {"type": "object", "additionalProperties": False, "properties": modules,
                                       "required": [name for name, spec in specs.items() if spec.get("required")]}
    return schema
