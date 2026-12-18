from __future__ import annotations

import functools
import json
import os
import posixpath
import re
from pathlib import Path

from .resources import (
    MANIFEST_DEFAULTS,
    DOTNET_SDK,
    payload_module,
    DOCS_TOKEN,
    DOCS_URL_TOKEN,
    CATALOG,
    KIT_MANIFEST,
    HERE,
    METHODOLOGY,
    SERVICE_AREAS,
    SETUP,
    layer_manifest,
    load_json,
    msg,
    docs_url,
    git,
    POSIX_MODES,
    Refusal,
    tracked_meta,
)


@functools.cache
def load_catalog() -> dict:
    return load_json(HERE / CATALOG, msg("no_kit", HERE / CATALOG))


@functools.cache
def load_methodology() -> dict:
    return load_json(HERE / "payload" / METHODOLOGY, msg("no_methodology", HERE))


def manifest_defaults():
    return payload_module("manifest_defaults", MANIFEST_DEFAULTS)


def found_files(root: Path | None, wanted) -> list[str]:
    if root is None:
        return []
    listed = git(root, "ls-files", "-z", "--cached", check=False).split("\0")
    return sorted(path for path in set(listed) if path and "node_modules/" not in path and wanted(path))


def ignored_found(root: Path | None, project: dict, catalog: dict) -> list[str]:
    files = found_files(root, bool)
    matches = payload_module("path_glob", ".harness/lib/path_glob.py").glob_matches
    return [item for item in manifest_defaults().ignored_candidates(project, catalog) if any(matches(item, path) for path in files)]


def effective(project: dict) -> dict:
    return manifest_defaults().effective(project, load_catalog())


def lookup(data: dict, path: str, missing=None):
    node = data
    for step in path.split("."):
        if not isinstance(node, dict) or step not in node:
            return missing
        node = node[step]
    return node


GIT = manifest_defaults().GIT


def formerly(spec: dict) -> dict[str, str]:
    return {meta["formerly"]: name for name, meta in spec.get("extensions", {}).items() if meta.get("formerly")}


def modules_of(project: dict) -> dict:
    found = project.get("modules")
    return found if isinstance(found, dict) else {}


def is_on(entry) -> bool:
    return manifest_defaults().module_on(entry)


def enabled(project: dict) -> frozenset[str]:
    return manifest_defaults().enabled(project)


def setting(project: dict, path: str, key: str, missing=None):
    name, _, extension = path.partition("/")
    entry = project.get(GIT) if name == GIT else modules_of(project).get(name)
    if not is_on(entry):
        return missing
    holder = ((entry.get("extensions") or {}).get(extension) or {}).get("settings") if extension else entry.get("settings")
    return holder.get(key, missing) if isinstance(holder, dict) else missing


def catalog_setting(path: str, key: str) -> dict:
    name, _, extension = path.partition("/")
    spec = load_catalog()[GIT] if name == GIT else load_catalog()["modules"].get(name, {})
    holder = spec.get("extensions", {}).get(extension, {}) if extension else spec
    return holder.get("settings", {}).get(key, {})


def setting_or_default(project: dict, path: str, key: str):
    return setting(project, path, key, catalog_setting(path, key).get("default"))


def condition_path(kind: str, value: str) -> str | None:
    return value if kind == "module" else None


def setting_condition(value: str) -> tuple[str, str, str]:
    place, _, expected = value.partition("=")
    path, _, key = place.rpartition(".")
    return path, key, expected


def holds(condition: str, project: dict) -> bool:
    if condition == "always":
        return True
    kind, _, value = condition.partition(":")
    paths = [condition_path(kind, item) for item in value.split("|")]
    if None not in paths:
        return any(path in enabled(project) for path in paths)
    if kind == "setting":
        path, key, expected = setting_condition(value)
        return str(setting_or_default(project, path, key)) == expected
    if kind == "seed":
        seed = manifest_defaults().doc_places(project["docs"])[value] + "/README.md"
        return not manifest_defaults().switched_off((project.get("seeds") or {}).get(seed))
    return bool(lookup(project, condition))


def missing_path(meta: dict, paths: frozenset[str]) -> str | None:
    choices = file_modules(meta)
    if not any(path in paths for path in choices):
        return choices[0]
    return next((path for path in meta.get("also", []) if not any(option in paths for option in path.split("|"))), None)


def wanted(meta: dict, paths: frozenset[str]) -> bool:
    return missing_path(meta, paths) is None


EXPLICIT_PLACES = ("shell",)


def shipped_bytes(kit_dir: Path, kit: dict, path: str, meta: dict) -> bytes:
    data = (kit_dir / "payload" / path).read_bytes()
    if DOCS_TOKEN.encode() in data:
        data = data.replace(DOCS_TOKEN.encode(), docs_url(kit, tracked_meta(meta)).encode())
    data = data.replace(DOCS_URL_TOKEN.encode(), docs_url(kit).encode())
    return data


@functools.cache
def docs_defaults() -> tuple[tuple[str, str], ...]:
    return tuple(sorted(manifest_defaults().doc_places(load_catalog()["docs"]).items(), key=lambda pair: -len(pair[1])))


def docs_target(path: str, project: dict) -> str:
    chosen = manifest_defaults().doc_places(project["docs"])
    for key, default in docs_defaults():
        if path == default or path.startswith(default + "/"):
            return chosen[key] + path[len(default):]
    return path


def owner(meta: dict) -> str:
    return file_modules(meta)[0]


def file_modules(meta: dict) -> list[str]:
    module = meta.get("module", "core")
    return [module] if isinstance(module, str) else list(module)


FILE_FIELDS = ("module", "also", "app", "role", "place", "render", "extend", "executable", "optional")
SOURCE_KEYS = ("leaks",)


@functools.cache
def path_pattern(glob: str) -> re.Pattern[str]:
    parts = re.split(r"(\*\*/|\*\*|\*|\?)", glob)
    wild = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    return re.compile("".join(wild.get(part, re.escape(part)) for part in parts) + r"\Z")


def kit_files(kit: dict, modes: dict[str, bool]) -> dict[str, dict]:
    table = {}
    for path in sorted(set(modes) | set(kit["files"])):
        rules = [rule for rule in kit["pathRules"] if path_pattern(rule["glob"]).match(path)]
        if not rules and path not in kit["files"]:
            continue
        meta = {"role": "managed"}
        for layer in [*rules, kit["files"].get(path, {})]:
            also = meta.get("also", [])
            meta.update((key, value) for key, value in layer.items() if key != "glob")
            if also:
                meta["also"] = also + [item for item in layer.get("also", []) if item not in also]
        if modes.get(path):
            meta["executable"] = True
        table[path] = {key: meta[key] for key in FILE_FIELDS if key in meta}
    return table


def payload_modes(folder: Path) -> dict[str, bool]:
    if not (folder / ".git").exists():
        raise Refusal(msg("kit_source_no_git", folder))
    top = git(folder, "rev-parse", "--show-toplevel")
    if os.path.normcase(Path(top).resolve()) != os.path.normcase(folder.resolve()):
        raise Refusal(msg("kit_source_no_git", folder))
    modes = {}
    for line in git(folder, "ls-files", "-s", "-z", "--", "payload").split("\0"):
        if "\t" in line:
            meta, path = line.split("\t", 1)
            modes[path] = meta.startswith("100755")
    for path in git(folder, "ls-files", "-z", "--others", "--exclude-standard", "--", "payload").split("\0"):
        if path:
            modes[path] = POSIX_MODES and os.access(folder / path, os.X_OK)
    return {path.removeprefix("payload/"): executable for path, executable in modes.items() if (folder / path).is_file()}


def load_kit(folder: Path) -> dict:
    kit = load_json(folder / KIT_MANIFEST, msg("no_kit", folder))
    if "pathRules" in kit:
        kit["files"] = kit_files(kit, payload_modes(folder))
        del kit["pathRules"]
    return kit


def shape_problems(value, spec: dict, where: str = "") -> list[str]:
    layer_manifest()
    return manifest_defaults().shape_problems(value, spec, where)


def app_shape(field: str) -> dict:
    return manifest_defaults().manifest_shape(load_catalog(), load_methodology())["properties"]["apps"]["properties"][field]


def manifest_place(path: str) -> str:
    places = []
    for each in path.split("|"):
        name, _, extension = each.partition("/")
        places.append(f"modules.{name}.extensions.{extension}" if extension else f"modules.{name}")
    return "|".join(places)


def module_problems(project: dict, catalog: dict) -> list[str]:
    paths = enabled(project)
    problems = [msg("param_module_required", manifest_place(name)) for name, spec in catalog["modules"].items()
                if spec.get("required") and name not in paths]
    for name, entry in modules_of(project).items():
        spec = catalog["modules"].get(name, {})
        if not is_on(entry):
            continue
        extensions = [extension for extension in entry.get("extensions") or {} if f"{name}/{extension}" in paths]
        bounds = spec.get("select", {"max": 0})
        low, high = bounds.get("min", 0), bounds.get("max")
        if len(extensions) < low or high is not None and len(extensions) > high:
            problems.append(msg("param_extension_count", name, len(extensions), low, "-" if high is None else high))
        holders = [(name, spec)] + [(f"{name}/{extension}", spec.get("extensions", {}).get(extension, {})) for extension in extensions]
        problems += [msg("param_module_requires", manifest_place(path), manifest_place(required))
                     for path, meta in holders for required in unmet(meta, paths)]
    problems += [msg("param_agent_off", f"{manifest_place(path)}.settings.agent", value) for path in sorted(paths)
                 if (value := setting(project, path, "agent")) and f"agents/{value}" not in paths]
    return problems


def branch_problems(base: str, release: str) -> list[str]:
    return [msg("param_same_branches", base)] if base and base == release else []


def full_check(check) -> bool:
    return isinstance(check, str) and bool(check.strip()) and "TODO" not in check


def package_scripts(package: Path) -> dict | None:
    if not package.is_file():
        return None
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    scripts = data.get("scripts") if isinstance(data, dict) else None
    return scripts if isinstance(scripts, dict) else {}


def check_problem(stack: str, check: str, scripts: dict | None) -> str:
    npm = check.startswith("npm run ")
    if stack != "node":
        return msg("answer_stack_check", stack) if npm else ""
    if not npm:
        return msg("answer_node_check")
    script = (check.split()[2:3] or [""])[0]
    return msg("answer_node_script", script) if scripts is not None and script not in scripts else ""


WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def windows_paths(node, where: str) -> list[str]:
    if isinstance(node, str):
        return [msg("param_windows_path", where, node)] if WINDOWS_PATH.match(node) else []
    if isinstance(node, dict):
        return [line for key, value in node.items() for line in windows_paths(value, f"{where}.{key}")]
    if isinstance(node, list):
        return [line for value in node for line in windows_paths(value, where)]
    return []


def validate(raw: dict, root: Path, catalog: dict) -> list[str]:
    problems = [line for key in ("docs", "modules", "apps", SETUP) for line in windows_paths(raw.get(key), key)]
    problems += shape_problems(raw, manifest_defaults().manifest_shape(catalog, load_methodology()))
    if problems:
        return problems
    project = effective(raw)
    problems += branch_problems(project["git"]["settings"]["baseBranch"], project["git"]["settings"]["releaseBranch"])
    problems += module_problems(project, catalog)
    problems += seed_problems(project)
    for app in project.get("apps", []):
        problems += app_problems(app, root)
    return problems


def seed_problems(project: dict) -> list[str]:
    if not project.get("seeds"):
        return []
    optional = {docs_target(path, project): meta["optional"] for path, meta in load_kit(HERE)["files"].items() if "optional" in meta}
    rules, problems = project.get("rules") or {}, []
    for path, entry in (project.get("seeds") or {}).items():
        if path not in optional:
            problems.append(msg("param_seed_unknown", path, ", ".join(sorted(optional))))
        elif manifest_defaults().switched_off(entry):
            problems += [msg("param_seed_rule", path, rule) for rule in optional[path] if not manifest_defaults().switched_off(rules.get(rule))]
    return problems


def app_problems(app: dict, root: Path) -> list[str]:
    where, path, stack = app["id"], app["path"], app["stack"]
    problems = [msg("param_app_id_reserved", where, ", ".join(SERVICE_AREAS))] if where in SERVICE_AREAS else []
    if not (root / path).is_dir():
        problems.append(msg("param_app_path", where, path))
    elif path != posixpath.normpath(path) or path.startswith("/"):
        problems.append(msg("param_app_path_form", where, path, posixpath.normpath(path).strip("/")))
    package = root / path / "package.json"
    if stack == "node" and not package.is_file():
        problems.append(msg("param_node_package", where, path))
    if stack == "dotnet" and not inside(root, app.get("solution"), Path.is_file):
        problems.append(msg("param_solution", where, app.get("solution") or "-"))
    elif stack == "dotnet":
        problems += outside_projects(app, root)
    entries = app.get("entries", {})
    for role, entry in entries.items():
        cwd = entry.get("cwd", path)
        if "command" not in entry:
            if entry.get("enabled") is not False and not entry.get("gate"):
                problems.append(msg("param_app_entry_empty", where, role))
        elif not full_check(entry["command"]):
            problems.append(msg("param_app_check", where))
        elif not inside(root, cwd, Path.is_dir):
            problems.append(msg("param_app_entry_cwd", where, role, cwd))
        elif entry["command"].startswith("npm run ") and (
                problem := check_problem("node", entry["command"], package_scripts(root / cwd / "package.json") or {})):
            problems.append(msg("param_app_entry_script", where, role, cwd, problem))
    problems += [msg("param_app_config_missing", where, config) for config in app.get("configs", [])
                 if not inside(root, config, Path.is_file)]
    problems += [msg("param_app_uses_missing", where, folder) for folder in app.get("uses", [])
                 if not inside(root, folder, Path.is_dir)]
    if "architecture" not in (load_catalog()["stacks"].get(stack) or {}).get("roles", {}) and "architecture" not in entries:
        problems.append(msg("param_architecture", where, stack))
    return problems


def outside_projects(app: dict, root: Path) -> list[str]:
    folder = (root / app["path"]).resolve()
    try:
        projects = payload_module("dotnet_sdk", DOTNET_SDK).solution_projects(root / app["solution"])
    except (OSError, ValueError, SyntaxError):
        return []
    return [msg("param_solution_project_outside", app["id"], app["solution"], Path(os.path.relpath(project, root)).as_posix(), app["path"])
            for project in projects if not project.resolve().is_relative_to(folder)]


def inside(root: Path, value, present) -> bool:
    return isinstance(value, str) and bool(value) and value == posixpath.normpath(value) and not value.startswith("/") \
        and (root / value).resolve().is_relative_to(root.resolve()) and present(root / value)


def role_off(app: dict, role: str) -> bool:
    return layer_manifest()["role_off"](app, role)


def unmet(spec: dict, paths: frozenset[str]) -> list[str]:
    return manifest_defaults().unmet(spec, paths)
