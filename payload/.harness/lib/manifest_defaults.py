from __future__ import annotations

import copy


def module_on(entry: object) -> bool:
    return isinstance(entry, dict) and "off" not in entry


SIDES = ("backend", "frontend")


def enabled(project: dict) -> frozenset[str]:
    paths = {"core"}
    modules = project.get("modules") if isinstance(project.get("modules"), dict) else {}
    for name, entry in modules.items():
        if not module_on(entry):
            continue
        paths.add(name)
        for extension in entry.get("extensions") if isinstance(entry.get("extensions"), dict) else {}:
            paths.add(f"{name}/{extension}")
            if name in SIDES:
                paths.add(f"stack/{extension}")
    return frozenset(paths)


def _met(meta: dict, paths: frozenset[str]) -> bool:
    stacks = [f"stack/{stack}" for stack in meta.get("stacks", [])]
    return ((not meta.get("side") or meta["side"] in paths) and (not stacks or any(stack in paths for stack in stacks))
            and all(required in paths for required in meta.get("requires", [])))


def _setting_defaults(spec: dict, paths: frozenset[str]) -> dict:
    return {key: copy.deepcopy(meta["default"]) for key, meta in (spec.get("settings") or {}).items()
            if isinstance(meta, dict) and "default" in meta and _met(meta, paths)}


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


def effective(project: dict, catalog: dict) -> dict:
    data = copy.deepcopy(project) if isinstance(project, dict) else {}
    agents = {key: meta["default"] for key, meta in (catalog.get("agents") or {}).items() if "default" in meta}
    if agents:
        data["agents"] = _merged(agents, data.get("agents") if isinstance(data.get("agents"), dict) else {})
    docs = catalog.get("docs") or {}
    own = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    found = _merged(docs.get("defaults") or {}, {key: value for key, value in own.items() if key not in docs.get("paths", [])})
    for key in docs.get("paths", []):
        value = own.get(key)
        found[key] = _union(list((docs.get("defaults") or {}).get(key, [])), value if isinstance(value, list) else [])
    if found:
        data["docs"] = found
    modules = data.get("modules") if isinstance(data.get("modules"), dict) else {}
    paths = enabled(data)
    for name, entry in modules.items():
        spec = (catalog.get("modules") or {}).get(name) or {}
        if not module_on(entry) or not spec:
            continue
        settings = _setting_defaults(spec, paths)
        if settings or "settings" in entry:
            entry["settings"] = _merged(settings, entry.get("settings") if isinstance(entry.get("settings"), dict) else {})
        for extension, values in (entry.get("extensions") or {}).items():
            defaults = _setting_defaults((spec.get("extensions") or {}).get(extension) or {}, paths)
            if defaults and isinstance(values, dict):
                entry["extensions"][extension] = _merged(defaults, values)
    return data


def stripped(project: dict, catalog: dict) -> dict:
    data = copy.deepcopy(project) if isinstance(project, dict) else {}
    agents = {key: meta["default"] for key, meta in (catalog.get("agents") or {}).items() if "default" in meta}
    if isinstance(data.get("agents"), dict):
        data["agents"] = _pruned(agents, data["agents"]) or {}
        if not data["agents"]:
            del data["agents"]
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
    modules = data.get("modules") if isinstance(data.get("modules"), dict) else {}
    paths = enabled(data)
    for name, entry in modules.items():
        spec = (catalog.get("modules") or {}).get(name) or {}
        if not module_on(entry) or not spec:
            continue
        if isinstance(entry.get("settings"), dict):
            entry["settings"] = _pruned(_setting_defaults(spec, paths), entry["settings"]) or {}
            if not entry["settings"]:
                del entry["settings"]
        for extension, values in (entry.get("extensions") or {}).items():
            if isinstance(values, dict):
                entry["extensions"][extension] = _pruned(
                    _setting_defaults((spec.get("extensions") or {}).get(extension) or {}, paths), values) or {}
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
