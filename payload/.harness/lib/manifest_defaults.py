from __future__ import annotations

import copy
import json
import posixpath
import re

STACK = "stack"
RULE_MODULE = "rule"


def module_on(entry: object) -> bool:
    return isinstance(entry, dict) and "off" not in entry


def _modules(project: dict) -> dict:
    found = project.get("modules") if isinstance(project, dict) else None
    return found if isinstance(found, dict) else {}


def _extensions(entry: object) -> dict:
    found = entry.get("extensions") if module_on(entry) else None
    return {name: value for name, value in found.items() if module_on(value)} if isinstance(found, dict) else {}


def _apps(project: dict) -> list[dict]:
    found = project.get("apps") if isinstance(project, dict) else None
    return [app for app in found if isinstance(app, dict)] if isinstance(found, list) else []


def app_stacks(project: dict) -> list[str]:
    return list(dict.fromkeys(app["stack"] for app in _apps(project) if isinstance(app.get("stack"), str)))


def app_prefix(path: str) -> str:
    folder = posixpath.normpath(path).strip("/")
    return "" if folder == "." else folder + "/"


def dotnet_apps(project: dict) -> list[dict]:
    return [app for app in _apps(project) if app.get("stack") == "dotnet" and isinstance(app.get("solution"), str) and app["solution"]]


def dotnet_solutions(project: dict) -> list[str]:
    return list(dict.fromkeys(app["solution"] for app in dotnet_apps(project)))


def enabled(project: dict, rules: list | tuple = ()) -> frozenset[str]:
    paths = {"core"}
    for name, entry in _modules(project).items():
        if not module_on(entry):
            continue
        paths.add(name)
        paths.update(f"{name}/{extension}" for extension in _extensions(entry))
    paths.update(f"{STACK}/{stack}" for stack in app_stacks(project))
    given = project.get("rules") if isinstance(project, dict) and isinstance(project.get("rules"), dict) else {}
    paths.update(f"{RULE_MODULE}/{record['id']}" for record in rules if isinstance(record, dict) and record.get("module", "core") in paths
                 and not (isinstance(given.get(record["id"]), dict) and "off" in given[record["id"]]))
    return frozenset(paths)


def _setting_defaults(spec: dict, paths: frozenset[str]) -> dict:
    return {key: copy.deepcopy(meta["default"]) for key, meta in (spec.get("settings") or {}).items()
            if isinstance(meta, dict) and "default" in meta
            and all(required in paths for required in meta.get("requires", []))}


def merged(default, value):
    if isinstance(default, dict) and isinstance(value, dict):
        return {**{key: copy.deepcopy(item) for key, item in default.items() if key not in value},
                **{key: merged(default.get(key), item) for key, item in value.items()}}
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
        holder["settings"] = merged(defaults, given)


def effective(project: dict, catalog: dict) -> dict:
    data = copy.deepcopy(project) if isinstance(project, dict) else {}
    docs = catalog.get("docs") or {}
    own = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    found = merged(docs.get("defaults") or {}, {key: value for key, value in own.items() if key not in docs.get("unions", [])})
    for key in docs.get("unions", []):
        value = own.get(key)
        found[key] = _union(list((docs.get("defaults") or {}).get(key, [])), value if isinstance(value, list) else [])
    if found:
        data["docs"] = found
    specs = catalog.get("modules") or {}
    modules = data["modules"] = _modules(data)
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
            if key in docs.get("unions", []) and isinstance(value, list):
                kept = [item for item in value if not _covered(item, defaults.get(key, []))]
                if kept:
                    own[key] = kept
            elif (kept := _pruned(defaults.get(key), value)) not in (None, {}):
                own[key] = kept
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
KINDS = {"text": str, "texts": list, "number": (int, float), "records": list, "choice": str, "choices": list,
         "flag": bool, "object": dict}
OFF = {"shape": "object", "required": True, "properties": {
    "reason": {"shape": "text", "required": True}, "replacement": {"shape": "text"}}}


def _item(spec: dict) -> dict:
    if spec["shape"] == "texts":
        return {"shape": "text", **({"pattern": spec["pattern"]} if "pattern" in spec else {})}
    if spec["shape"] == "choices":
        return {"shape": "choice", "values": spec["values"]}
    fields = spec.get("fields", {})
    return {"shape": "object", "properties": spec.get("properties") or {
        name: {"shape": "text", "required": name in fields.get("required", [])}
        for name in [*fields.get("required", []), *fields.get("optional", [])]}}


def shape_problems(value, spec: dict, where: str) -> list[str]:
    from platform_messages import msg

    sources = spec.get("sources", ["literal"])
    if isinstance(value, dict) and value.keys() & {"secret", "env"} and set(sources) - {"literal"}:
        kind = "secret" if "secret" in value else "env"
        if kind not in sources or set(value) - {kind, "default" if kind == "env" else kind} \
                or not isinstance(value[kind], str) or not re.fullmatch(ENV_NAME, value[kind]):
            return [msg("shape_value", where, json.dumps(value, ensure_ascii=False), f"{{{kind}: {ENV_NAME}}}")]
        return shape_problems(value["default"], {**spec, "sources": ["literal"]}, where) if "default" in value else []
    shape = spec["shape"] if "literal" in sources else "/".join(sources)
    if not isinstance(value, KINDS.get(shape, ())) or isinstance(value, bool) != (shape == "flag"):
        return [msg("shape_value", where, json.dumps(value, ensure_ascii=False), shape)]
    if spec.get("required") and "default" not in spec and value in ("", []) and spec.get("minimum") != 0:
        return [msg("shape_missing", where)]
    expected = spec.get("pattern") or ", ".join(spec.get("values", [])) or spec.get("minimum")
    if shape == "text" and "pattern" in spec and not re.fullmatch(spec["pattern"], value) \
            or shape == "choice" and value not in spec["values"] or shape == "number" and value < spec.get("minimum", value):
        return [msg("shape_value", where, json.dumps(value, ensure_ascii=False), expected)]
    if shape in ("texts", "choices", "records"):
        found = [line for index, item in enumerate(value) for line in shape_problems(item, _item(spec), f"{where}[{index}]")]
        keys = [item.get(spec["key"]) for item in value if isinstance(item, dict)] if "key" in spec else []
        return found + [msg("shape_value", where, key, spec["key"]) for key in {key for key in keys if keys.count(key) > 1}]
    if shape != "object":
        return []
    if spec.get("off") and "off" in value:
        kept = {"settings": spec["properties"]["settings"]} if spec["off"] == "settings" else {}
        return shape_problems(value, {"shape": "object", "properties": {"off": OFF, **kept}}, where)
    properties, each = spec.get("properties"), spec.get("each")
    if each is not None and isinstance(spec.get("default"), dict) and spec["default"]:
        properties, each = dict.fromkeys(spec["default"], each), None
    found = [msg("shape_missing", f"{where}.{name}" if where else name) for name, inner in (properties or {}).items()
             if inner.get("required") and "default" not in inner and name not in value]
    for name, item in value.items():
        place = f"{where}.{name}" if where else name
        inner = (properties or {}).get(name, each)
        if inner is None and properties is not None or "names" in spec and not re.fullmatch(spec["names"], name):
            found.append(msg("shape_unknown", place))
        elif inner is not None:
            found += shape_problems(item, inner, place)
    return found


def _holder(spec: dict, extensions: dict | None = None) -> dict:
    settings = spec.get("settings") or {}
    properties = {"settings": {"shape": "object", "properties": settings,
                               "required": any(meta.get("required") and "default" not in meta for meta in settings.values())}}
    if extensions:
        properties["extensions"] = {"shape": "object", "properties": extensions}
    return {"shape": "object", "off": True, "properties": properties}


ID = "[a-z][a-z0-9-]*"
TEXT = {"shape": "text"}
TEXTS = {"shape": "texts"}
COMMAND = {"shape": "text", "pattern": r"[^\n]*\S[^\n]*", "required": True}
BRANCH = {"shape": "text", "pattern": r"[\w./-]+", "required": True}
DOC_PATH = {"shape": "text", "pattern": r"(?!(?:.*/)?\.{1,2}(?:/|$))[\w.-]+(?:/[\w.-]+)*"}
DOC_INDEX = {"shape": "text", "pattern": r"(?!(?:.*/)?\.{1,2}/)[\w.-]+(?:/[\w.-]+)*/[\w.-]+\.md"}
ROLES = "format|lint|analyze|architecture|test"
RULE = {"doc": {"shape": "text", "pattern": r"[^\s#]+(#\S+)?", "required": True}, "gate": TEXT, "command": TEXTS,
        "inputs": TEXTS, "copies": TEXTS, "base": {"shape": "flag"},
        "module": {"shape": "text", "pattern": ID + "(/[a-z0-9-]+)?"}}
COMMITS = ["feat", "fix", "docs", "refactor", "arch", "perf", "test", "build", "ci", "chore", "style", "revert"]
STACKS = ["node", "dotnet", "python", "go", "jvm", "other"]
DOC_KEYS = ("instructionRoots", "machineTextPrefixes", "liveDocPrefixes", "typedPrefixes", "generatedSegments",
            "historicalPrefixes", "generatedPrefixes")
APP = {
    "id": {"shape": "text", "pattern": "[a-z0-9][a-z0-9-]*", "required": True}, "path": {**TEXT, "required": True},
    "stack": {"shape": "choice", "values": STACKS, "required": True}, "check": COMMAND,
    "entries": {"shape": "object", "names": ROLES, "each": {"shape": "object", "properties": {"command": COMMAND, "cwd": TEXT, "off": {**OFF, "required": False}}}},
    "waivers": {"shape": "object", "names": ROLES, "each": {**TEXT, "required": True}},
    "configs": TEXTS, "uses": TEXTS, "doc": TEXT, "skill": TEXT, "solution": TEXT,
}
MANIFEST = {
    "project": {"shape": "object", "required": True, "properties": {
        "name": {"shape": "text", "pattern": "[A-Za-z0-9][A-Za-z0-9 ._-]*", "required": True},
        "gitConfigPrefix": {"shape": "text", "pattern": "[a-z0-9][a-z0-9-]*", "required": True}}},
    "git": {"shape": "object", "required": True, "properties": {
        "baseBranch": BRANCH, "releaseBranch": BRANCH,
        "branchConvention": {"shape": "choice", "values": ["conventional", "gitflow"], "required": True}}},
    "docs": {"shape": "object", "properties": {key: TEXTS for key in DOC_KEYS}},
    "apps": {"shape": "records", "key": "id", "properties": APP},
    "rules": {"shape": "object", "names": ID, "each": {"shape": "object", "off": True, "properties": RULE}},
    "policies": {"shape": "object", "properties": {
        "issues": {"shape": "object", "properties": {"priorities": TEXTS, "types": {"shape": "object", "names": ID, "each": {
            "shape": "object", "properties": {"commit": {"shape": "choice", "values": COMMITS, "required": True}}}}}},
        "size": {"shape": "object", "properties": {"exclude": TEXTS}},
        "findings": {"shape": "object", "properties": {"defer": TEXTS}}}},
    "setup": {"shape": "object", "properties": {"snapshot": {"shape": "texts", "pattern": COMMAND["pattern"]},
                                                "session": {"shape": "texts", "pattern": COMMAND["pattern"]}}},
}


def manifest_shape(catalog: dict, methodology: dict) -> dict:
    specs = catalog.get("modules") or {}
    modules = {name: {**_holder(spec, {extension: _holder(meta) for extension, meta in (spec.get("extensions") or {}).items()}),
                      "required": bool(spec.get("required"))} for name, spec in specs.items()}
    known = {rule["id"]: {"shape": "object", "off": "settings", "properties": {
        "settings": {"shape": "object", "properties": rule.get("settings") or {}}}} for rule in methodology.get("rules", [])}
    rules = {**MANIFEST["rules"], "properties": known}
    paths = {"shape": "object", "properties": {key: DOC_INDEX if key == "index" else DOC_PATH
                                               for key in (catalog.get("docs") or {}).get("defaults", {}).get("paths", {})}}
    docs = {**MANIFEST["docs"], "properties": {**MANIFEST["docs"]["properties"], "paths": paths}}
    return {"shape": "object", "properties": {**MANIFEST, "docs": docs, "rules": rules,
                                              "modules": {"shape": "object", "required": True, "properties": modules}}}
