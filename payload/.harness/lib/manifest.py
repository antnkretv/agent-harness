from __future__ import annotations

import copy
import functools
import importlib
import json
import os
from pathlib import Path
import re
import sys

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import manifest_defaults  # noqa: E402
from path_glob import glob_matches  # noqa: E402
from manifest_defaults import GIT, STACK, dotnet_solutions, effective, kit_gates, manifest_shape, merged, module_gates, module_on, shape_problems, switched_off  # noqa: E402

MANIFEST = "project/manifest.json"
AGENTS = "agents"
CI_MODULES = ("ci", "release")
CATALOG = "state/modules.json"
METHODOLOGY = "methodology.json"
KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_FILES = ("project/", "settings.env")
_CACHE: dict[str, dict] = {}
GIVEN: dict[str, str] = {}
SEEN: set[str] = set()
CREDENTIAL_URL = re.compile(r"(\w+://)[^\s/@]+@")


def project_root() -> str:
    layer = os.path.normpath(os.path.join(KIT, "..", ".."))
    if os.path.basename(KIT) == "kit" and os.path.basename(os.path.dirname(KIT)) == ".harness":
        return layer
    folder = os.path.abspath(os.getcwd())
    while True:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    given = os.environ.get("AGENT_PROJECT_DIR")
    return os.path.abspath(given) if given else layer


_ROOT = project_root()


def root() -> str:
    return _ROOT


def harness_file(file: str) -> str:
    if file.startswith(PROJECT_FILES):
        return os.path.join(_ROOT, ".harness", file)
    found = os.path.join(KIT, file)
    source = file == CATALOG and os.path.basename(os.path.dirname(KIT)) == "payload" and not os.path.exists(found)
    return os.path.join(KIT, "..", "..", "installer", "modules.json") if source else found


def set_root(path: str) -> None:
    global _ROOT
    _ROOT = os.path.abspath(path)
    _CACHE.clear()


def _data(file: str) -> dict:
    if file in _CACHE:
        return _CACHE[file]
    try:
        with open(harness_file(file), encoding="utf-8") as handle:
            loaded = json.load(handle)
        _CACHE[file] = loaded if isinstance(loaded, dict) else {}
    except Exception:
        _CACHE[file] = {}
    if file == MANIFEST:
        _CACHE[file] = project_values(_CACHE[file])
    return _CACHE[file]


def project_values(raw: dict) -> dict:
    return effective(raw, _data(CATALOG))


def project() -> dict:
    return _data(MANIFEST)


def _walk(path: str, file: str):
    node = _data(file)
    for step in [s.strip('"') for s in path.split(".") if s]:
        if step.endswith("[]"):
            node = node.get(step[:-2]) if isinstance(node, dict) else None
            if not isinstance(node, list):
                return None
            return node
        if not isinstance(node, dict) or step not in node:
            return None
        node = node[step]
    return node


def get(path: str, default, file: str = MANIFEST):
    value = _walk(path, file)
    if value is None or isinstance(value, (list, dict)):
        return default
    return value


def machine_text() -> list[str]:
    paths = enabled(_data(MANIFEST))
    found = list(catalog().get("machineText") or [])
    for name, spec in (catalog().get("modules") or {}).items():
        found += [item for extension, meta in (spec.get("extensions") or {}).items() if f"{name}/{extension}" in paths
                  for item in meta.get("machineText") or []]
    return found


def extension_paths(*keys: str) -> list[str]:
    paths = enabled(_data(MANIFEST))
    found = []
    for path, spec in manifest_defaults.catalog_specs(catalog()).items():
        node = spec.get("paths") or {} if path in paths else {}
        for key in keys:
            node = node.get(key) or {} if isinstance(node, dict) else {}
        found += node if isinstance(node, list) else []
    return list(dict.fromkeys(found))


def ignored(path: str) -> bool:
    return any(glob_matches(item, path) for item in project().get("ignored") or [])


def git_prefix() -> str:
    return manifest_defaults.git_prefix(project())


def doc_path(name: str) -> str:
    return str(manifest_defaults.doc_places(project().get("docs") or {})[name] if name == "platform" else required(f"docs.{name}"))


def required(path: str):
    value = _walk(path, MANIFEST)
    if value is None or isinstance(value, (list, dict)) or value == "":
        from platform_messages import msg

        raise KeyError(msg("manifest_key_missing", path))
    return value


def values(path: str, file: str = MANIFEST):
    if "[]." in path:
        head, field = path.split("[].", 1)
        items = _walk(head + "[]", file)
        if not isinstance(items, list):
            return None
        return [i.get(field) for i in items if isinstance(i, dict) and i.get(field) is not None]
    node = _walk(path, file)
    if node is None:
        return None
    return node if isinstance(node, list) else [node]


def get_list(path: str, default, file: str = MANIFEST):
    value = values(path, file) if "[]." in path else _walk(path, file)
    return value if isinstance(value, list) else default


def get_record(path: str, default, file: str = MANIFEST):
    value = _walk(path, file)
    return value if isinstance(value, dict) else default


def get_records(path: str, default, file: str = MANIFEST):
    value = _walk(path, file)
    if isinstance(value, list) and all(isinstance(i, dict) for i in value):
        return value or default
    return default


APP_ROLES = ("format", "lint", "analyze", "architecture", "test")


def app_entries(app: dict) -> dict[str, dict]:
    entries = app.get("entries") if isinstance(app.get("entries"), dict) else {}
    folder = str(app.get("path") or ".")
    return {role: {"command": str(entry.get("command") or "").strip(), "cwd": str(entry.get("cwd") or folder),
                   **({"gate": entry["gate"]} if isinstance(entry.get("gate"), str) and entry["gate"] else {}),
                   **({"off": manifest_off()} if switched_off(entry) else {})}
            for role in APP_ROLES if isinstance(entry := entries.get(role), dict)
            and (str(entry.get("command") or "").strip() or entry.get("gate"))}


def own_entries(app: dict) -> dict[str, dict]:
    own: dict[str, dict] = {}
    for role, entry in app_entries(app).items():
        if entry["command"] and (entry["command"], entry["cwd"]) not in {(seen["command"], seen["cwd"]) for seen in own.values()}:
            own[role] = entry
    return own


def role_off(app: dict, role: str) -> bool:
    entries = app.get("entries") if isinstance(app.get("entries"), dict) else {}
    return switched_off(entries.get(role))


def manifest_off(path: str = "") -> dict:
    from platform_messages import msg

    return {"reason": msg("off_manifest"), "module": path}


def unset_roles(app: dict) -> list[str]:
    entries = app_entries(app)
    return [role for role in APP_ROLES if role not in entries and not role_off(app, role)]


def methodology(path: str = ""):
    node = _data(METHODOLOGY)
    for step in path.split(".") if path else ():
        if not isinstance(node, dict) or step not in node:
            from platform_messages import msg

            raise KeyError(msg("methodology_key_missing", path, step))
        node = node[step]
    return node


def enabled(project: dict) -> frozenset[str]:
    return manifest_defaults.enabled(project)


def skills() -> dict[str, dict]:
    return {name: entry for name, entry in methodology("entries").items() if entry["kind"] == "skill"}


def catalog() -> dict:
    return _data(CATALOG)


def catalog_module(name: str) -> dict:
    return (catalog().get(GIT) if name == GIT else (catalog().get("modules") or {}).get(name)) or {}


def catalog_spec(path: str) -> dict:
    return manifest_defaults.catalog_specs(catalog()).get(path) or {}


def module_entry(project: dict, name: str):
    return project.get(GIT) if name == GIT else (project.get("modules") or {}).get(name)


def event_readers() -> list[str]:
    return sorted(path for path, spec in manifest_defaults.catalog_specs(_data(CATALOG)).items() if spec.get("events"))


def module_setting(project: dict, module: str, key: str):
    entry = module_entry(project, module)
    values = entry.get("settings") or {} if module_on(entry) else {}
    return values[key] if key in values else catalog_module(module)["settings"][key]["default"]


def workflow(role: str) -> str:
    known = catalog_module(GIT).get("extensions") or {}
    return next((str(known[name]["workflows"][role]) for name in extensions(GIT)
                 if role in (known.get(name) or {}).get("workflows", {})), "")


def off_texts(catalog: dict, project: dict, path: str) -> dict:
    from platform_messages import msg

    name, _, extension = path.partition("/")
    entry = (project.get("modules") or {}).get(name)
    holder = ((entry.get("extensions") or {}).get(extension) if extension else entry) if isinstance(entry, dict) else None
    if switched_off(holder):
        return manifest_off(path)
    if name == STACK:
        return {"reason": msg("off_stack", extension), "module": path}
    if own := (manifest_defaults.catalog_specs(catalog).get(path) or {}).get("off"):
        return {"reason": own["reason"], "module": path}
    if extension and module_on(entry):
        return {"reason": msg("off_extension", extension, name), "module": path}
    off = ((catalog.get("modules") or {}).get(name) or {}).get("off") or {}
    return {"reason": off.get("reason", msg("off_module", name)), "module": path}


def rule_records(methodology: dict, project: dict, catalog: dict) -> list[dict]:
    given = project.get("rules") if isinstance(project.get("rules"), dict) else {}
    paths = enabled(project)
    records, known = [dict(record) for record in methodology.get("checks", [])], set(kit_gates(methodology, catalog))
    for record in methodology.get("rules", []):
        record = dict(record)
        if switched_off(given.get(record.get("id"))):
            record["off"] = manifest_off()
        records.append(record)
    for record in module_gates(catalog):
        if record["module"] not in paths:
            record["off"] = off_texts(catalog, project, record["module"])
        records.append(record)
    return records + [{"id": name, **record, **({"off": manifest_off()} if switched_off(record) else {})}
                      for name, record in given.items() if name not in known and isinstance(record, dict)]


def rules() -> list[dict]:
    return rule_records(_data(METHODOLOGY), _data(MANIFEST), _data(CATALOG))


def rules_by_id() -> dict[str, dict]:
    return {record["id"]: record for record in rules() if record.get("id")}


def entry_extensions(entry: object) -> dict[str, dict]:
    if not module_on(entry) or not isinstance(entry.get("extensions"), dict):
        return {}
    return {name: holder.get("settings") if isinstance(holder.get("settings"), dict) else {}
            for name, holder in entry["extensions"].items() if module_on(holder)}


def extensions(module: str) -> dict[str, dict]:
    return entry_extensions(module_entry(_data(MANIFEST), module))


def module_paths() -> list[str]:
    return sorted(enabled(_data(MANIFEST)) - {"core"})


def ci_on() -> bool:
    return any(path.partition("/")[0] in CI_MODULES for path in module_paths())


def modules_at(folder: str) -> set[str]:
    try:
        with open(os.path.join(folder, ".harness", MANIFEST), encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return set()
    return enabled(project_values(raw)) if isinstance(raw, dict) else set()


def _settings(path: str) -> tuple[dict, dict] | None:
    name, _, extension = path.partition("/")
    entry = module_entry(_data(MANIFEST), name)
    if not module_on(entry):
        return None
    spec = catalog_module(name)
    if extension:
        values = extensions(name).get(extension)
        spec = (spec.get("extensions") or {}).get(extension) or {}
    else:
        values = entry.get("settings") if isinstance(entry.get("settings"), dict) else {}
    return (values, spec) if values is not None else None


def policy(path: str, every: bool = False):
    value = copy.deepcopy(methodology(f"policies.{path}"))
    paths = enabled(_data(MANIFEST))
    sources = [meta.get("policies") or {} for name, spec in (_data(CATALOG).get("modules") or {}).items()
               for extension, meta in (spec.get("extensions") or {}).items() if every or f"{name}/{extension}" in paths]
    sources += [meta.get("policies") or {} for name, meta in (_data(CATALOG).get("stacks") or {}).items()
                if every or f"{STACK}/{name}" in paths]
    sources.append(get_record("policies", {}))
    for source in sources:
        value = _joined(value, _walk_value(source, path))
    return value


def _walk_value(node, path: str):
    for step in path.split("."):
        if not isinstance(node, dict) or step not in node:
            return None
        node = node[step]
    return node


def _joined(kit, extra):
    if extra is None:
        return kit
    if isinstance(kit, dict) and isinstance(extra, dict):
        return {**kit, **{key: _joined(kit.get(key), item) for key, item in extra.items()}}
    if isinstance(kit, list) and isinstance(extra, list):
        return [*kit, *(item for item in extra if item not in kit)]
    return kit if kit is not None else extra


def problems(raw: dict | None = None, catalog: dict | None = None) -> list[str]:
    if raw is None:
        try:
            with open(harness_file(MANIFEST), encoding="utf-8") as handle:
                raw = json.load(handle)
        except (OSError, ValueError) as error:
            return [f"{MANIFEST}: {error}"]
    return shape_problems(raw, manifest_shape(_data(CATALOG) if catalog is None else catalog, _data(METHODOLOGY)), "")


def adapter_class(module: str, name: str):
    source, _, cls = (((catalog_module(module).get("extensions") or {}).get(name) or {}).get("adapter") or "").rpartition(".")
    return getattr(importlib.import_module(source), cls) if source else None


def adapter(module: str):
    for name, settings in extensions(module).items():
        if found := adapter_class(module, name):
            return found(settings)
    return None


def _reference(spec: dict, value) -> str:
    sources = spec.get("sources", ["literal"])
    if isinstance(value, dict) and "secret" in sources and set(value) == {"secret"}:
        return "secret"
    if isinstance(value, dict) and "env" in sources and "env" in value and set(value) <= {"env", "default"}:
        return "env"
    return ""


_SLOTS = {"secret": "SECRET", "env": "VAR"}


def in_ci() -> bool:
    return os.environ.get("CI") == "true"


def git_dir(root: Path) -> Path:
    folder = root / ".git"
    if folder.is_file():
        folder = root / folder.read_text(encoding="utf-8").partition(":")[2].strip()
    if not folder.is_dir():
        from platform_messages import msg
        raise FileNotFoundError(msg("no_git_dir", root))
    return folder


@functools.cache
def common_dir(root: Path) -> Path:
    folder = git_dir(root)
    common = folder / "commondir"
    if common.is_file():
        folder = folder / common.read_text(encoding="utf-8").strip()
    return folder.resolve()


TASK = "task.json"
PIPELINE = "pipeline.json"


def top(path: Path) -> Path:
    path = path.resolve()
    return next((folder for folder in (path, *path.parents) if (folder / ".git").exists()), path)


def installed_file(root: Path) -> Path:
    return root / methodology("tasks.session") / "installed.json"


def tasks_dir(root: Path) -> Path:
    return common_dir(root).parent / methodology("tasks.root")


def main_session(root: Path) -> Path:
    return common_dir(root).parent / methodology("tasks.session")


def json_file(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def task_folder(root: Path) -> Path | None:
    root = top(root)
    tasks = tasks_dir(root).resolve()
    if root.is_relative_to(tasks):
        return next((folder for folder in (root, *root.parents)
                     if folder != tasks and folder.is_relative_to(tasks) and (folder / TASK).is_file()), None)
    try:
        head = (git_dir(root) / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        head = ""
    branch = head.removeprefix("ref: refs/heads/") if head.startswith("ref: refs/heads/") else ""
    folder = tasks / branch if branch else None
    if folder and (folder / TASK).is_file():
        data = json_file(folder / TASK)
        if Path(os.path.normpath(folder / data.get("paths", {}).get("tree", ""))) == root:
            return folder
    if root != common_dir(root).parent:
        return None
    pointer = json_file(main_session(root) / PIPELINE).get("pipeline", {}).get("task", "")
    return tasks / pointer if pointer and (tasks / pointer / TASK).is_file() else None


def session_folder(root: Path) -> Path:
    folder = task_folder(root)
    return folder / methodology("tasks.paths.session") if folder else main_session(root)


def piped(root: Path) -> bool:
    folder = task_folder(root)
    return bool(json_file(folder / TASK).get("pipeline")) if folder else (main_session(root) / PIPELINE).is_file()


def main_root() -> str:
    try:
        return str(common_dir(Path(_ROOT)).parent)
    except OSError:
        return _ROOT


def local_settings() -> dict[str, str]:
    try:
        with open(os.path.join(main_root(), ".harness", "settings.env"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        lines = []
    pairs = (line.partition("=") for line in lines if not line.lstrip().startswith("#"))
    return {**{key.strip(): value.strip() for key, sign, value in pairs if sign and key.strip()}, **GIVEN}


def environ(name: str, kind: str = "secret") -> str:
    value = configured_value(name, kind)
    if kind == "secret" and value:
        SEEN.add(value)
    return value


def masked(text: object) -> str:
    text = CREDENTIAL_URL.sub(r"\1***@", str(text))
    for value in sorted(SEEN | {value for value in GIVEN.values() if value}, key=len, reverse=True):
        text = text.replace(value, "***")
    return text


def configured_value(name: str, kind: str) -> str:
    if kind == "secret" and not in_ci():
        return local_settings().get(name, "")
    if os.environ.get(name):
        return os.environ[name]
    prefix = _SLOTS[kind]
    for variable, value in os.environ.items():
        if variable.startswith(f"{prefix}_NAME_") and value == name:
            return os.environ.get(f"{prefix}_VALUE_{variable[len(prefix) + 6:]}", "")
    return ""


def setting(path: str, key: str, default=None):
    found = _settings(path)
    if found is None:
        return default
    values, entry = found
    spec = (entry.get("settings") or {}).get(key) or {}
    value = values.get(key, spec.get("default"))
    kind = _reference(spec, value)
    if kind == "secret":
        return environ(str(value["secret"])) or default
    if kind == "env":
        return environ(str(value["env"]), "env") or value.get("default", default)
    return default if value is None else value


def rule_setting(rule: str, key: str):
    given = (project().get("rules") or {}).get(rule)
    values = given.get("settings") if isinstance(given, dict) and isinstance(given.get("settings"), dict) else {}
    default = rules_by_id()[rule]["settings"][key]["default"]
    return merged(default, values[key]) if key in values else copy.deepcopy(default)


def project_solutions() -> list[str]:
    return dotnet_solutions(project())


def references(path: str, kind: str) -> list[str]:
    found = _settings(path)
    if found is None:
        return []
    values, entry = found
    names = []
    for key, spec in (entry.get("settings") or {}).items():
        value = values.get(key, spec.get("default"))
        if _reference(spec, value) == kind:
            names.append(str(value[kind]))
    return names


def secrets(path: str) -> list[str]:
    found = _settings(path)
    if found is None:
        return []
    values, entry = found
    names = [str(name) for name in entry.get("secrets") or []]
    if "agent" in (entry.get("settings") or {}):
        names += secrets(f"{AGENTS}/{setting(path, 'agent')}")
    for key, spec in (entry.get("settings") or {}).items():
        chosen = spec.get("secrets") if isinstance(spec.get("secrets"), dict) else {}
        names += [str(name) for name in chosen.get(str(values.get(key, spec.get("default")))) or []]
    return list(dict.fromkeys(names + references(path, "secret")))


def secrets_use(path: str) -> str:
    found = _settings(path)
    name = path.partition("/")[0]
    return str((found[1] if found else {}).get("secretsUse") or catalog_module(name).get("secretsUse") or "")


def slot_names(paths: list[str]) -> tuple[list[str], list[str]]:
    chosen = [enabled for enabled in module_paths() for path in paths
              if enabled == path or "/" not in path and enabled.startswith(path + "/")]
    found = {kind: [name for path in chosen for name in references(path, kind)] for kind in _SLOTS}
    return list(dict.fromkeys(found["secret"])), list(dict.fromkeys(found["env"]))


def main() -> int:
    import argparse
    import json

    from platform_messages import msg

    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prefix")
    got = commands.add_parser("get")
    got.add_argument("file", metavar="ФАЙЛ")
    got.add_argument("path", metavar="ПУТЬ")
    slotted = commands.add_parser("slots")
    slotted.add_argument("paths", nargs="+", metavar="ПУТЬ")
    slotted.add_argument("--slots", type=int, default=3)
    slotted.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command == "prefix":
        print(git_prefix())
        return 0
    if args.command == "get":
        found = values(args.path, args.file)
        if found is None:
            return 1
        for item in found:
            if item is not None:
                print(item if not isinstance(item, bool) else str(item).lower())
        return 0
    names, variables = slot_names(args.paths)
    for kind, found in (("secret", names), ("var", variables)):
        if len(found) > args.slots:
            print(msg("manifest_slots_over", kind, len(found), args.slots, ", ".join(found)), file=sys.stderr)
            return 1
    if args.json:
        print(json.dumps({"secret": names, "var": variables}, ensure_ascii=False))
        return 0
    for kind, found in (("secret", names), ("var", variables)):
        for number, name in enumerate(found, 1):
            print(f"{kind}-{number}={name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
