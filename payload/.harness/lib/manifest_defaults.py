from __future__ import annotations

import copy
import json
import posixpath
import re

STACK = "stack"
GIT = "git"


def switched_off(entry: object) -> bool:
    return isinstance(entry, dict) and entry.get("enabled") is False


def module_on(entry: object) -> bool:
    return isinstance(entry, dict) and not switched_off(entry)


def _modules(project: dict) -> dict:
    found = project.get("modules") if isinstance(project, dict) else None
    return found if isinstance(found, dict) else {}


def _git(project: dict) -> dict:
    found = project.get("git") if isinstance(project, dict) else None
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


def enabled(project: dict) -> frozenset[str]:
    paths = {"core", GIT}
    paths.update(f"{GIT}/{extension}" for extension in _extensions(_git(project)))
    for name, entry in _modules(project).items():
        if not module_on(entry):
            continue
        paths.add(name)
        paths.update(f"{name}/{extension}" for extension in _extensions(entry))
    paths.update(f"{STACK}/{stack}" for stack in app_stacks(project))
    return frozenset(paths)


def unmet(spec: dict, paths: frozenset[str]) -> list[str]:
    return [required for required in spec.get("requires", []) if not paths & set(required.split("|"))]


def owned_keys(meta: dict, paths: frozenset[str]) -> list[str]:
    return [key for key, required in meta.get("keyRequires", {}).items() if not unmet({"requires": required}, paths)]


def owned_value(meta: dict, value, paths: frozenset[str]):
    if "keyRequires" not in meta or not isinstance(value, dict):
        return value
    kept = owned_keys(meta, paths)
    return {key: item for key, item in value.items() if key in kept or key not in meta["keyRequires"]}


def settings_in_force(specs: dict, paths: frozenset[str]) -> dict:
    return {key: meta for key, meta in specs.items() if isinstance(meta, dict) and not unmet(meta, paths)
            and ("keyRequires" not in meta or owned_keys(meta, paths))}


def setting_defaults(specs: dict, paths: frozenset[str]) -> dict:
    return {key: owned_value(meta, copy.deepcopy(meta["default"]), paths)
            for key, meta in settings_in_force(specs, paths).items() if "default" in meta}


def setting_holders(project: dict, catalog: dict, rules: list = ()) -> list[tuple[str, dict, dict | None]]:
    found = []

    def walk(prefix: str, holder: object, spec: dict | None) -> None:
        if not isinstance(holder, dict):
            return
        found.append((prefix, holder, None if spec is None else spec.get("settings") or {}))
        extensions = holder.get("extensions") if not switched_off(holder) else None
        for name, part in extensions.items() if isinstance(extensions, dict) else ():
            walk(f"{prefix}.extensions.{name}", part, None if spec is None else (spec.get("extensions") or {}).get(name))

    data = project if isinstance(project, dict) else {}
    walk(GIT, data.get(GIT), catalog.get(GIT))
    for name, entry in _modules(data).items():
        walk(f"modules.{name}", entry, (catalog.get("modules") or {}).get(name))
    known = {rule["id"]: rule for rule in rules}
    given = data.get("rules")
    for name, entry in given.items() if isinstance(given, dict) else ():
        walk(f"rules.{name}", entry, known.get(name))
    return found


def git_prefix(project: dict) -> str:
    name = str(((project.get("project") if isinstance(project, dict) else None) or {}).get("name") or "")
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "-", name.lower())).strip("-") or "project"


PLATFORM_DOCS = ("adr", "architecture", "delivery", "operations", "requirements")


def doc_places(docs: dict) -> dict:
    platform = posixpath.commonpath([str(docs[key]) for key in PLATFORM_DOCS if isinstance(docs.get(key), str)])
    return {**docs, "platform": platform}


def ignored_candidates(project: dict, catalog: dict) -> list:
    stacks = catalog.get("stacks") or {}
    return list(dict.fromkeys(item for stack in app_stacks(project) for item in (stacks.get(stack) or {}).get("ignored") or []))


def catalog_specs(catalog: dict) -> dict[str, dict]:
    return {path: spec for name, module in (catalog.get("modules") or {}).items()
            for path, spec in [(name, module), *((f"{name}/{extension}", meta) for extension, meta in (module.get("extensions") or {}).items())]}


def module_gates(catalog: dict) -> list[dict]:
    return [{"id": name, "module": path, **gate} for path, spec in catalog_specs(catalog).items()
            for name, gate in (spec.get("gates") or {}).items()]


def kit_gates(methodology: dict, catalog: dict) -> dict[str, dict]:
    return {record["id"]: record for record in [*methodology.get("checks", []), *methodology.get("rules", []), *module_gates(catalog)]}


def merged(default, value):
    if isinstance(default, dict) and isinstance(value, dict):
        return {**{key: copy.deepcopy(item) for key, item in default.items() if key not in value},
                **{key: merged(default.get(key), item) for key, item in value.items()}}
    return copy.deepcopy(value)


def _holder_settings(holder: dict, defaults: dict) -> None:
    given = holder.get("settings") if isinstance(holder.get("settings"), dict) else {}
    if defaults or given:
        holder["settings"] = merged(defaults, given)


def effective(project: dict, catalog: dict) -> dict:
    data = copy.deepcopy(project) if isinstance(project, dict) else {}
    own = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    data["docs"] = merged(catalog.get("docs") or {}, own)
    data["modules"] = _modules(data)
    data[GIT] = _git(data)
    paths = enabled(data)
    for _, holder, specs in setting_holders(data, catalog):
        if specs is not None and module_on(holder):
            _holder_settings(holder, setting_defaults(specs, paths))
    return data


ENV_NAME = "[A-Z][A-Z0-9_]*"
SECRET_NAME = "(?!GITHUB_)" + ENV_NAME
KINDS = {"text": str, "texts": list, "number": (int, float), "records": list, "choice": str, "choices": list,
         "flag": bool, "object": dict}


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
        name = SECRET_NAME if kind == "secret" else ENV_NAME
        if kind not in sources or set(value) - {kind, "default" if kind == "env" else kind} \
                or not isinstance(value[kind], str) or not re.fullmatch(name, value[kind]):
            return [msg("shape_value", where, json.dumps(value, ensure_ascii=False), f"{{{kind}: {name}}}")]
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
    if spec.get("off") and value.get("enabled") is False:
        kept = {key: inner for key, inner in spec["properties"].items() if key in ("enabled", *OFF_KEPT[spec["off"]])}
        return shape_problems(value, {"shape": "object", "properties": kept}, where)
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


def _holder(spec: dict, extensions: dict | None = None, flag: bool = True) -> dict:
    settings = {key: meta for key, meta in (spec.get("settings") or {}).items()}
    properties = {"settings": {"shape": "object", "properties": settings,
                               "required": any(meta.get("required") and "default" not in meta for meta in settings.values())}}
    if flag:
        properties["enabled"] = ENABLED
    if extensions:
        properties["extensions"] = {"shape": "object", "properties": extensions}
    return {"shape": "object", "off": "holder" if flag else None, "properties": properties}


ID = "[a-z][a-z0-9-]*"
ENABLED = {"shape": "flag", "required": True}
OFF_KEPT = {"holder": (), "settings": ("settings",), "entry": ("command", "cwd", "gate")}
TEXT = {"shape": "text"}
TEXTS = {"shape": "texts"}
COMMAND = {"shape": "text", "pattern": r"[^\n]*\S[^\n]*", "required": True}
BRANCH = {"shape": "text", "pattern": r"[\w./-]+", "required": True}
DOC_PATH = {"shape": "text", "pattern": r"(?!(?:.*/)?\.{1,2}(?:/|$))[\w.-]+(?:/[\w.-]+)*"}
DOC_INDEX = {"shape": "text", "pattern": r"(?!(?:.*/)?\.{1,2}/)[\w.-]+(?:/[\w.-]+)*/[\w.-]+\.md"}
ROLES = "format|lint|analyze|architecture|test"
RULE = {"doc": {"shape": "text", "pattern": r"[^\s#]+(#\S+)?", "required": True}, "gate": TEXT, "command": TEXTS,
        "inputs": TEXTS, "copies": TEXTS, "base": {"shape": "flag"}}
COMMITS = ["feat", "fix", "docs", "refactor", "arch", "perf", "test", "build", "ci", "chore", "style", "revert"]
STACKS = ["node", "dotnet", "python", "go", "jvm", "other"]
APP = {
    "id": {"shape": "text", "pattern": "[a-z0-9][a-z0-9-]*", "required": True}, "path": {**TEXT, "required": True},
    "stack": {"shape": "choice", "values": STACKS, "required": True},
    "entries": {"shape": "object", "names": ROLES, "each": {"shape": "object", "off": "entry", "properties": {
        "enabled": ENABLED, "command": {**COMMAND, "required": False}, "cwd": TEXT}}},
    "configs": TEXTS, "uses": TEXTS, "doc": TEXT, "skill": TEXT, "solution": TEXT,
}
MANIFEST = {
    "project": {"shape": "object", "required": True, "properties": {
        "name": {"shape": "text", "pattern": "[A-Za-z0-9][A-Za-z0-9 ._-]*", "required": True}}},
    "ignored": TEXTS,
    "apps": {"shape": "records", "key": "id", "properties": APP},
    "rules": {"shape": "object", "names": ID, "each": {"shape": "object", "properties": {
        **RULE, "enabled": ENABLED, "settings": {"shape": "object"}}}},
    "seeds": {"shape": "object", "each": {"shape": "object", "off": "holder", "properties": {"enabled": ENABLED}}},
    "policies": {"shape": "object", "properties": {"findings": {"shape": "object", "properties": {"defer": TEXTS}}}},
    "setup": {"shape": "object", "properties": {"snapshot": {"shape": "texts", "pattern": COMMAND["pattern"]},
                                                "session": {"shape": "texts", "pattern": COMMAND["pattern"]},
                                                "kitCopy": {"shape": "flag"}}},
}


def manifest_shape(catalog: dict, methodology: dict) -> dict:
    specs = catalog.get("modules") or {}
    modules = {name: {**_holder(spec, {extension: _holder(meta) for extension, meta in (spec.get("extensions") or {}).items()}),
                      "required": bool(spec.get("required"))} for name, spec in specs.items()}
    git_spec = catalog.get(GIT) or {}
    git = {**_holder(git_spec, {extension: _holder(meta, flag=False) for extension, meta in (git_spec.get("extensions") or {}).items()},
                     flag=False), "required": True}
    known = {rule["id"]: {"shape": "object", "off": "settings", "properties": {
        "enabled": ENABLED, "settings": {"shape": "object", "properties": rule.get("settings") or {}}}}
             for rule in methodology.get("rules", [])}
    rules = {**MANIFEST["rules"], "properties": known}
    docs = {"shape": "object", "properties": {key: DOC_INDEX if key == "index" else DOC_PATH for key in catalog.get("docs") or {}}}
    gates = sorted({gate for stack in (catalog.get("stacks") or {}).values() for gate in (stack.get("roles") or {}).values()})
    entry = MANIFEST["apps"]["properties"]["entries"]["each"]
    apps = {**MANIFEST["apps"], "properties": {**APP, "entries": {**APP["entries"], "each": {**entry, "properties": {
        **entry["properties"], "gate": {"shape": "choice", "values": gates}}}}}}
    return {"shape": "object", "properties": {**MANIFEST, GIT: git, "docs": docs, "rules": rules, "apps": apps,
                                              "modules": {"shape": "object", "required": True, "properties": modules}}}
