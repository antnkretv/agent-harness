from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path

from .catalog import (
    branch_problems,
    enabled,
    entries_shape,
    inapplicable,
    is_on,
    load_catalog,
    lookup,
    modules_of,
    own_reason,
    package_scripts,
    unmet,
    validate,
    waivers_shape,
)
from .documents import json_text
from .questions import (
    MISSING,
    PACKED,
    Pending,
    Question,
    Session,
    choice_answers,
    choice_groups,
    docs_list,
    listed,
    matching,
    module_parser,
    object_parser,
    one_of,
    option,
    optional_text,
    present,
    setting_parser,
)
from .resources import (
    ANSWERS,
    APP_FIELDS,
    BRANCH,
    BRANCH_CONVENTIONS,
    CONFIG,
    DOCS,
    DOCS_KEYS,
    RETIRED_DOCS,
    GIT_PREFIX,
    HERE,
    IDENTITY,
    INSTALLED_CATALOG,
    KNOWN_STACKS,
    NAME,
    NONE,
    OFF,
    ON,
    OWN_SECTIONS,
    PROJECT,
    PROJECT_NAME,
    Refusal,
    SERVICE_AREAS,
    SIDES,
    STACKS_WITH_ADAPTER,
    app_roles,
    git,
    load_json,
    msg,
    sha256,
    slug,
)

CORE_BEFORE_MODULES = {"modules.check-text": ["docs", "text-registry", "code-comments"], "modules.test-usefulness": ON,
                       "modules.ci-check": ON}
ORIGIN = re.compile(r"^(?:(?P<scheme>[a-z][a-z0-9+.-]*)://)?(?:[^@/]+@)?(?P<host>[^:/@]+)(?::(?P<port>\d+))?[:/](?P<path>[^:]+?)(?:\.git)?/*$")


def origin_url(root: Path | None) -> str:
    return git(root, "remote", "get-url", "origin", check=False) if root is not None else ""


def origin_parts(root: Path | None) -> dict[str, str]:
    url = origin_url(root)
    found = ORIGIN.match(url)
    if not found or url.startswith("file:") or len(found["host"]) < 2:
        return {}
    scheme = found["scheme"] if found["scheme"] in ("http", "https") else "https"
    port = f":{found['port']}" if found["port"] and scheme == found["scheme"] else ""
    return {"url": re.sub(r"//[^@/]+@", "//", url), "host": found["host"].lower(), "path": found["path"].strip("/"),
            "server": f"{scheme}://{found['host']}{port}"}


def folder_name(root: Path | None) -> str:
    if root is None:
        return "project"
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    clone = Path(common) if common else None
    return clone.parent.name if clone is not None and clone.name == ".git" else root.name


HOSTS = {"github.com": "github", "gitlab.com": "gitlab"}
EXTRAS, SOLUTIONS, PACKAGES = "extras", "solutions", "packages"
TREE_ONLY = (EXTRAS, SOLUTIONS, PACKAGES)
STAND = re.compile(r"stand\.([1-9][0-9]*)\.(name|url|more)")
YES, NO = "yes", "no"
STAND_LIST = "modules.stands.extensions.mcp-stand.list"
CI_USERS = ("ci-agent", "issue-agent", "alert-triage")
WEB = frozenset({"react", "react-dom", "vue", "svelte", "@sveltejs/kit", "@angular/core", "next", "nuxt", "vite", "astro",
                 "solid-js", "preact", "lit", "@remix-run/react", "gatsby", "@vitejs/plugin-react"})
SCRIPTS_FIRST = ("check", "test", "lint", "build")


def configured(s: Session) -> dict:
    origin = origin_parts(s.root)
    identity = identity_of(s)
    forge = forge_of(s, origin)
    checked = s.ask(yesno("modules.ci-check", s.catalog["modules"]["ci-check"]["question"], ON)) == ON
    tracker_of(s, forge, origin)
    agents = s.ask(module_question(s, "modules.agents", "agents", "multi", s.catalog["modules"]["agents"]["default"]))
    if checked:
        review = s.ask(yesno("modules.review", s.catalog["modules"]["review"]["question"], OFF))
    else:
        review = OFF
        s.pick("modules.review", OFF)
    mode = "ci" if review == ON else "local"
    if "modules.review" in s.incoming:
        s.pick("modules.agents.settings.review", mode)
    else:
        derive(s, "modules.agents.settings.review", mode)
    apps = apps_of(s, identity["project"]["name"])
    extras_of(s, agents, review == ON)
    modules = module_entries(s)
    own = {key: s.value(key, object_parser, {}, decision=False) for key in OWN_SECTIONS}
    return {"_": [msg("project_note_1"), msg("project_note_2")], **identity,
            "docs": docs_entries(s, modules), "agents": agent_entries(s), "apps": apps, "modules": modules,
            **{key: value for key, value in own.items() if value}}


def yesno(ident: str, text: str, default: str) -> Question:
    return Question(ident, "yesno", text, [option(ON, msg("option_yes")), option(OFF, msg("option_no"))], default,
                    one_of([ON, OFF]))


def derive(s: Session, key: str, value) -> None:
    entry = s.answers.get(key)
    if entry is None or entry.get("by") == "default":
        s.pick(key, value)


def identity_of(s: Session) -> dict:
    folder = folder_name(s.root)
    name = s.ask(Question("project.name", "text", msg("q_project_name"), [], folder, matching(PROJECT_NAME)))
    base = s.ask(Question("git.baseBranch", "text", msg("q_base_branch"), [], "develop", matching(BRANCH)))

    def release_branch(raw) -> str:
        value = matching(BRANCH)(raw)
        problems = branch_problems(base, value)
        if problems:
            raise ValueError(problems[0])
        return value

    release = s.ask(Question("git.releaseBranch", "text", msg("q_release_branch"), [], "master", release_branch))
    prefix = s.value("project.gitConfigPrefix", matching(GIT_PREFIX), slug(name).strip("-") or "project", decision=False)
    convention = s.value("git.branchConvention", one_of(list(BRANCH_CONVENTIONS)), BRANCH_CONVENTIONS[0], decision=False)
    return {"project": {"name": name, "gitConfigPrefix": prefix},
            "git": {"baseBranch": base, "releaseBranch": release, "branchConvention": convention}}


def forge_of(s: Session, origin: dict) -> str:
    spec = s.catalog["modules"]["forge"]
    names = list(spec["extensions"])
    host = origin.get("host", "")
    forge = HOSTS.get(host)
    if forge is None:
        guess = next((name for name in names if host and spec["extensions"][name].get("origin", "-") in host), names[0])
        forge = s.ask(Question("modules.forge", "single", spec["question"],
                               [option(name, spec["extensions"][name]["title"]) for name in names], guess, one_of(names)))
    else:
        derive(s, "modules.forge", forge)
        stored = s.answers["modules.forge"].get("value", s.answers["modules.forge"].get("raw"))
        forge = stored if stored in names else forge
    where = f"modules.forge.extensions.{forge}"
    if origin.get("path"):
        derive(s, f"{where}.{'repo' if forge == 'github' else 'project'}", origin["path"])
        derive(s, f"{where}.url", "https://github.com" if host == "github.com" else origin["server"])
    derive(s, "modules.runners", "github-actions" if forge == "github" else "gitlab-runner")
    return forge


def tracker_of(s: Session, forge: str, origin: dict) -> str:
    spec = s.catalog["modules"]["tracker"]
    names = list(spec["extensions"])
    options = [option(name, spec["extensions"][name]["title"]) for name in names] + [option(OFF, msg("option_no"))]
    tracker = s.ask(Question("modules.tracker", "single", spec["question"], options, OFF, one_of([*names, OFF])))
    if tracker == "github-issues" and forge == "github" and origin.get("path"):
        derive(s, "modules.tracker.extensions.github-issues.repo", origin["path"])
    elif tracker != OFF and s.root is not None:
        asked_settings(s, "tracker", [tracker])
    return tracker


def asked_settings(s: Session, module: str, chosen: list[str]) -> None:
    spec = s.catalog["modules"][module]
    for key, meta in spec.get("settings", {}).items():
        if "question" in meta:
            setting_ask(s, module, "", key)
    for extension in chosen:
        for key, meta in spec.get("extensions", {}).get(extension, {}).get("settings", {}).items():
            if "question" in meta:
                setting_ask(s, module, extension, key)


def setting_ask(s: Session, module: str, extension: str, key: str):
    spec = s.catalog["modules"][module]
    meta = spec["extensions"][extension]["settings"][key] if extension else spec["settings"][key]
    where = f"{module}/{extension}" if extension else module
    ident = f"modules.{module}.extensions.{extension}.{key}" if extension else f"modules.{module}.settings.{key}"
    parse = setting_parser(where, key, meta)
    if meta["shape"] == "choice":
        labels = meta.get("labels", {})
        return s.ask(Question(ident, "single", meta["question"], [option(value, labels.get(value, value)) for value in meta["values"]],
                              meta.get("default"), parse))
    def text(raw):
        if meta.get("required") and not str(raw).strip():
            raise ValueError(msg("answer_empty"))
        return parse(raw)
    return s.ask(Question(ident, "text", meta["question"], [], meta.get("default"), text))


def module_question(s: Session, ident: str, name: str, kind: str, default, names: list[str] | None = None) -> Question:
    spec = s.catalog["modules"][name]
    names = names if names is not None else list(spec.get("extensions", {}))
    return Question(ident, kind, spec["question"], [option(item, spec["extensions"][item]["title"]) for item in names], default,
                    module_parser(names, 1, None, True) if kind == "multi" else one_of(names))


def found_files(root: Path | None, wanted) -> list[str]:
    if root is None:
        return []
    listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", check=False).split("\0")
    return sorted(path for path in set(listed) if path and "node_modules/" not in path and wanted(path))


def folder_of(path: str) -> str:
    return posixpath.dirname(path) or "."


def subset(values: list[str]):
    def parse(raw) -> list[str]:
        picked = listed(raw)
        unknown = [value for value in picked if value not in values]
        if unknown:
            raise ValueError(msg("answer_not_option", ", ".join(map(str, unknown)), ", ".join(values)))
        return [value for value in values if value in picked]
    return parse


def known_apps(s: Session) -> list[dict]:
    ids = s.stored("apps", lambda raw: [item for item in listed(raw) if isinstance(item, str) and NAME.match(item)])
    apps = []
    for name in ids if ids is not MISSING else []:
        app = {"id": name}
        for key in APP_FIELDS:
            parse = APP_PARSERS.get(key, optional_text)
            found = s.stored(f"apps.{name}.{key}", parse)
            if found is not MISSING and found not in ("", None, [], {}):
                app[key] = found
        if app.get("path") and app.get("stack"):
            if "side" not in app:
                package = s.root / app["path"] / "package.json" if s.root else None
                app["side"] = node_side(package) if app["stack"] == "node" and package else "backend"
            apps.append(app)
    return apps


def solution_of(s: Session, app: dict, solutions: list[str]) -> str | None:
    stored = s.stored("modules.backend.extensions.dotnet.solution", optional_text)
    inside = [path for path in solutions if folder_of(path) == app["path"]
              or folder_of(path).startswith(app["path"] + "/") or app["path"].startswith(folder_of(path) + "/")
              or folder_of(path) == "."]
    if stored is not MISSING and stored in inside:
        return stored
    named = [path for path in inside if posixpath.basename(path) in app.get("check", "")]
    return (named or inside or [None])[0]


def apps_of(s: Session, project: str) -> list[dict]:
    known = known_apps(s)
    asked_before = "apps" in s.answers
    solutions = found_files(s.root, lambda path: path.endswith((".sln", ".slnx")))
    packages = [folder_of(path) for path in found_files(s.root, lambda path: posixpath.basename(path) == "package.json")
                if package_scripts(s.root / path)]
    old_solutions = [found for app in known if app["stack"] == "dotnet" and (found := solution_of(s, app, solutions))]
    old_packages = [app["path"] for app in known if app["stack"] == "node"]
    solutions = sorted(set(solutions) | set(old_solutions))
    packages = sorted(set(packages) | set(old_packages))
    chosen_solutions = s.ask(Question(SOLUTIONS, "multi", msg("q_solutions"), [option(path, path) for path in solutions], [],
                                      subset(solutions)), inferred=old_solutions if asked_before else None) if solutions else []
    chosen_packages = s.ask(Question(PACKAGES, "multi", msg("q_packages"), [option(path, path) for path in packages], [],
                                     subset(packages)), inferred=old_packages if asked_before else None) if packages else []
    linked: dict[str, list[str]] = {}
    for app in known:
        if app["stack"] == "dotnet" and (found := solution_of(s, app, solutions)):
            linked.setdefault(found, []).append(app["path"])
    selected = [("dotnet", folder, path) for path in chosen_solutions for folder in linked.get(path, [folder_of(path)])] \
        + [("node", path, "") for path in chosen_packages]
    keys = {(stack, path) for stack, path, _ in selected}
    keys |= {("dotnet", app["path"]) for app in known if app["stack"] == "dotnet" and not solution_of(s, app, solutions)}
    apps = [app for app in known if app["stack"] not in STACKS_WITH_ADAPTER or (app["stack"], app["path"]) in keys]
    taken = {app["id"] for app in apps}
    for stack, path, solution in selected:
        if any((app["stack"], app["path"]) == (stack, path) for app in apps):
            continue
        name = app_id(path, project, stack, taken)
        taken.add(name)
        if stack == "dotnet":
            file = posixpath.basename(solution)
            check = s.value(f"apps.{name}.check", present,
                            f"dotnet build {file} -c Release && dotnet test {file} -c Release --no-build", decision=False)
            app = {"id": name, "path": path, "side": "backend", "stack": "dotnet", "check": check}
        else:
            scripts = list(package_scripts(s.root / path / "package.json") or {})
            commands = [f"npm run {script}" for script in scripts]
            first = next((f"npm run {script}" for script in SCRIPTS_FIRST if script in scripts), commands[0])
            check = s.ask(Question(f"apps.{name}.check", "single", msg("q_app_check", path),
                                   [option(command, script) for command, script in zip(commands, scripts)], first, one_of(commands)))
            app = {"id": name, "path": path, "side": node_side(s.root / path / "package.json"), "stack": "node", "check": check}
        apps.append(app)
    for app in known:
        if app not in apps:
            for key in APP_FIELDS:
                s.answers.pop(f"apps.{app['id']}.{key}", None)
    for app in apps:
        for key in APP_FIELDS:
            if key in app:
                s.answers[f"apps.{app['id']}.{key}"] = s.answers.get(f"apps.{app['id']}.{key}") or {"value": app[key], "by": "owner"}
    s.pick("apps", [app["id"] for app in apps])
    if apps or solutions or packages or not any(f"modules.{side}" in s.answers for side in SIDES):
        sides_of(s, apps, chosen_solutions)
    return apps


def app_id(path: str, project: str, stack: str, taken: set[str]) -> str:
    base = re.sub(r"^[^a-z0-9]+|-+$", "", slug(posixpath.basename(path) if path != "." else project)) or "app"
    for name in (base, f"{base}-{stack}", *(f"{base}-{index}" for index in range(2, 100))):
        if name not in taken and name not in SERVICE_AREAS:
            return name
    raise Refusal(msg("configure_app_id", path))


def node_side(package: Path) -> str:
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "backend"
    names = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        if isinstance(data.get(key), dict):
            names |= set(data[key])
    return "frontend" if names & WEB else "backend"


def sides_of(s: Session, apps: list[dict], solutions: list[str]) -> None:
    backend = [app for app in apps if app.get("side") == "backend"]
    frontend = [app for app in apps if app.get("side") == "frontend"]
    stacks = [stack for stack in s.catalog["modules"]["backend"]["extensions"] if any(app["stack"] == stack for app in backend)]
    s.pick("modules.backend", (stacks or [NONE]) if backend or not apps else OFF)
    s.pick("modules.frontend", "node" if frontend else OFF)
    if "dotnet" in stacks and solutions:
        s.pick("modules.backend.extensions.dotnet.solution", solutions[0])


def module_on(s: Session, name: str) -> bool | None:
    entry = s.answers.get(f"modules.{name}")
    if entry is None:
        return None
    value = entry.get("value", entry.get("raw"))
    return value not in (OFF, [OFF]) and value != "" and value is not None


def extras_of(s: Session, agents: list[str], review: bool) -> list[str]:
    catalog = s.catalog["modules"]
    paths = {"core", "ci-agent", "forge", "tracker"} if module_on(s, "tracker") else {"core", "ci-agent", "forge"}
    if module_on(s, "ci-check"):
        paths.add("ci-check")
    for name in ("forge", "tracker"):
        entry = s.answers.get(f"modules.{name}", {})
        value = entry.get("value", entry.get("raw"))
        if isinstance(value, str) and value != OFF:
            paths.add(f"{name}/{value}")
    names = [name for name in s.catalog["extras"] if not unmet(catalog[name], frozenset(paths))]
    known = [module_on(s, name) for name in names]
    inferred = [name for name, on in zip(names, known) if on] or [NONE] if any(on is not None for on in known) else None
    picked = s.ask(Question(EXTRAS, "multi", msg("q_extras"), [option(name, catalog[name]["item"]) for name in names]
                            + [option(NONE, msg("option_nothing"))], [NONE], module_parser([*names, NONE], 1, None, True)),
                   inferred=inferred)
    chosen = [name for name in picked if name != NONE]
    ci = any(name in chosen for name in CI_USERS) or review
    if ci:
        values = list(catalog["ci-agent"]["extensions"])
        first = next((agent for agent in agents if agent in values), values[0])
        model = s.ask(module_question(s, "modules.ci-agent", "ci-agent", "single", first))
        asked_settings(s, "ci-agent", [model])
    else:
        s.pick("modules.ci-agent", OFF)
    for name in s.catalog["extras"]:
        if name == "ci-agent":
            continue
        if name not in chosen:
            s.pick(f"modules.{name}", OFF)
        elif "question" in catalog[name]:
            spec = catalog[name]
            members = [item for item, meta in spec["extensions"].items() if not unmet(meta, frozenset(paths | side_paths(s)))]
            value = s.ask(module_question(s, f"modules.{name}", name, "multi", spec.get("default"), members))
            asked_settings(s, name, value)
        elif name == "stands":
            stands_of(s)
        else:
            members = list(catalog[name].get("extensions", {}))
            multi = catalog[name].get("select", {}).get("max") is None
            entry = s.answers.get(f"modules.{name}", {})
            kept = entry.get("value", entry.get("raw")) if module_on(s, name) else None
            s.pick(f"modules.{name}", kept if kept is not None else members if multi else members[0] if members else ON)
            asked_settings(s, name, members)
    return chosen


def side_paths(s: Session) -> set[str]:
    paths = set()
    for side in SIDES:
        entry = s.answers.get(f"modules.{side}", {})
        value = entry.get("value", entry.get("raw"))
        found = value if isinstance(value, list) else listed(value) if isinstance(value, str) else []
        if found and OFF not in found:
            paths.add(side)
            paths |= {f"stack/{item}" for item in found if item != NONE}
    return paths


def stands_of(s: Session) -> None:
    known = s.stored(STAND_LIST, lambda raw: raw if isinstance(raw, list) else json.loads(raw))
    known = [item for item in known if isinstance(item, dict)] if isinstance(known, list) else []
    if s.inferring and not known and module_on(s, "stands") and not any(STAND.fullmatch(key) for key in s.answers):
        s.pick("modules.stands", "mcp-stand")
        s.pick(STAND_LIST, [])
        return
    records, number = [], 1
    while True:
        old = known[number - 1] if number <= len(known) else {}
        name = s.ask(Question(f"stand.{number}.name", "text", msg("q_stand_name"), [], None, present), inferred=old.get("name"))
        url = s.ask(Question(f"stand.{number}.url", "text", msg("q_stand_url"), [], None, matching(r"https?://\S+")),
                    inferred=old.get("url"))
        record = {"name": name, "url": url}
        if old.get("token") and old.get("name") == name:
            record["token"] = old["token"]
        records.append(record)
        more = s.ask(Question(f"stand.{number}.more", "yesno", msg("q_stand_more"), [option(YES, msg("option_yes")),
                                                                                      option(NO, msg("option_no"))],
                              NO, one_of([YES, NO])), inferred=(YES if number < len(known) else NO) if known else None)
        if more == NO:
            break
        number += 1
    for key in [key for key in s.answers if (found := STAND.fullmatch(key)) and int(found[1]) > number]:
        del s.answers[key]
    s.pick("modules.stands", "mcp-stand")
    s.pick(STAND_LIST, records)


def agent_entries(s: Session) -> dict:
    return {key: s.value(f"agents.{key}", setting_parser("agents", key, meta), meta["default"])
            for key, meta in s.catalog["agents"].items()}


def docs_entries(s: Session, modules: dict) -> dict:
    docs = {**json.loads(json.dumps(DOCS)), **{key: value for key, value in s.value("docs", object_parser, {}, decision=False).items()
                                                if key not in RETIRED_DOCS}}
    for key in DOCS_KEYS:
        current = docs.get(key, [])
        docs[key] = s.value(f"docs.{key}", docs_list, list(current) if isinstance(current, list) else [], decision=False)
    return docs


def choice_values(name: str, spec: dict, paths: frozenset[str]) -> tuple[list[str], bool, dict]:
    extensions = [extension for extension, meta in spec.get("extensions", {}).items() if not unmet(meta, paths)]
    bounds = spec.get("select", {"max": 0})
    values = extensions + ([NONE if extensions else ON] if bounds.get("min", 0) == 0 else []) \
        + ([OFF] if not spec.get("required") else [])
    return values, bounds.get("max") is None or bounds["max"] > 1, bounds


def lenient(name: str, spec: dict, values: list[str], multi: bool, bounds: dict):
    strict = module_parser(values, bounds.get("min", 0), bounds.get("max"), multi)
    extensions = set(spec.get("extensions", {}))

    def parse(raw):
        picked = listed(raw) if multi else [raw[0] if isinstance(raw, list) and len(raw) == 1 else raw]
        kept = [item for item in picked if item in values or item not in extensions]
        return strict(kept if multi else (kept or [OFF])[0])
    return parse


def module_entries(s: Session) -> dict:
    entries: dict = {}
    for name in s.catalog["order"]:
        spec = s.catalog["modules"][name]
        paths = enabled({"modules": entries})
        if unmet(spec, paths):
            entries[name] = {"off": inapplicable(spec)}
            continue
        values, multi, bounds = choice_values(name, spec, paths)
        default = [item for item in spec.get("default", []) if item in values] if spec.get("required") else []
        default = default or ([OFF] if OFF in values else [values[0]])
        picked = s.value(f"modules.{name}", lenient(name, spec, values, multi, bounds), default if multi else default[0])
        picked = picked if isinstance(picked, list) else [picked]
        if OFF in picked:
            reason = spec.get("off", {}).get("reason", msg("off_module", name))
            entries[name] = {"off": s.value(f"modules.{name}.off", present, reason)}
            continue
        s.answers.pop(f"modules.{name}.off", None)
        chosen = [extension for extension in spec.get("extensions", {}) if extension in picked]
        entries[name] = module_settings(s, name, spec, chosen, entries)
    return entries


def module_settings(s: Session, name: str, spec: dict, chosen: list[str], entries: dict) -> dict:
    holders = [(f"modules.{name}.settings", name, spec.get("settings", {}))]
    holders += [(f"modules.{name}.extensions.{extension}", f"{name}/{extension}",
                 spec["extensions"][extension].get("settings", {})) for extension in chosen]
    paths = enabled({"modules": entries})
    ordered = []
    for prefix, where, specs in holders:
        values = {}
        for key, meta in specs.items():
            if unmet(meta, paths):
                continue
            found = s.value(f"{prefix}.{key}", setting_parser(where, key, meta), meta.get("default", MISSING),
                            decision=meta["kind"] == "decision")
            if found is not MISSING and not (found == "" and meta["kind"] == "fact" and "default" not in meta):
                values[key] = found
        ordered.append(values)
    entry = {"settings": ordered[0]} if spec.get("settings") else {}
    entry["extensions"] = dict(zip(chosen, ordered[1:]))
    return entry


APP_FACTS = frozenset({"path", "stack", "doc", "skill"})


def entries_parser(roles: tuple[str, ...]):
    def parse(raw) -> dict:
        value = {} if raw in ("", None) else object_parser(raw)
        if not entries_shape(value, roles):
            raise ValueError(msg("answer_entries", ", ".join(roles)))
        return value
    return parse


def waivers_parser(roles: tuple[str, ...]):
    def parse(raw) -> dict:
        value = {} if raw in ("", None) else object_parser(raw)
        if not waivers_shape(value, roles):
            raise ValueError(msg("answer_waivers", ", ".join(roles)))
        return value
    return parse


APP_PARSERS = {"path": matching(r"[^\s/][^\s]*"), "stack": one_of(list(KNOWN_STACKS)), "side": one_of(list(SIDES)),
               "check": present, "entries": entries_parser(app_roles()), "configs": docs_list,
               "waivers": waivers_parser(app_roles())}


def answers_from(project: dict, catalog: dict) -> dict:
    found: dict = {}
    modules = modules_of(project)
    found.update({key: lookup(project, key) for key in IDENTITY if lookup(project, key) is not None})
    found.update({f"agents.{key}": project["agents"][key] for key in catalog["agents"]
                  if isinstance(project.get("agents"), dict) and key in project["agents"]})
    docs = project.get("docs") if isinstance(project.get("docs"), dict) else {}
    found.update({f"docs.{key}": docs[key] for key in DOCS_KEYS if key in docs})
    if changed := {key: value for key, value in docs.items()
                   if key not in DOCS_KEYS + RETIRED_DOCS and DOCS.get(key) != value}:
        found["docs"] = changed
    found.update({key: project[key] for key in OWN_SECTIONS if isinstance(project.get(key), dict) and project[key]})
    for name, spec in catalog["modules"].items():
        entry = modules.get(name)
        if entry is None:
            continue
        if not is_on(entry):
            reason = entry.get("off") if isinstance(entry, dict) else None
            if reason != inapplicable(spec):
                found[f"modules.{name}"] = OFF
                if isinstance(reason, str) and not reason.strip():
                    raise Refusal(msg("configure_bad_answer", f"modules.{name}.off", msg("answer_empty")))
                if own_reason(spec, reason):
                    found[f"modules.{name}.off"] = reason
            continue
        extensions = entry.get("extensions") if isinstance(entry.get("extensions"), dict) else {}
        found.update(choice_answers(name, spec, list(extensions)))
        for key, value in (entry.get("settings") or {}).items():
            found[f"modules.{name}.settings.{key}"] = value
        for extension, values in extensions.items():
            for key, value in (values or {}).items():
                found[f"modules.{name}.extensions.{extension}.{key}"] = value
    apps = [app for app in project.get("apps", []) if isinstance(app, dict) and isinstance(app.get("id"), str)]
    if isinstance(project.get("apps"), list):
        found["apps"] = [app["id"] for app in apps]
    for app in apps:
        found.update({f"apps.{app['id']}.{key}": app[key] for key in APP_FIELDS if key in app})
    return found


def known_id(key: str, catalog: dict) -> None:
    parts = key.split(".")
    if len(parts) == 2 and parts[0] == "agents" and parts[1] in catalog["agents"]:
        return
    if key in ("apps", "docs", *TREE_ONLY, *OWN_SECTIONS) or key in IDENTITY or key.removeprefix("docs.") in DOCS_KEYS \
            or STAND.fullmatch(key):
        return
    if parts[0] == "apps" and len(parts) == 3 and NAME.match(parts[1]) and parts[2] in APP_FIELDS:
        return
    if parts[0] == "apps" and parts[-1] == "architectureGate":
        raise Refusal(msg("configure_architecture_gate", key, parts[1]))
    head, _, tail = key.removeprefix("modules.").partition(".")
    name, _, slot = head.partition(":")
    spec = catalog["modules"].get(name) if key.startswith("modules.") else None
    if spec is not None:
        if any(key == question.id for question in choice_groups(name, spec)) or tail == "off" and not slot:
            return
        group, _, rest = tail.partition(".")
        if group == "extensions":
            extension, _, rest = rest.partition(".")
            specs = spec.get("extensions", {}).get(extension, {}).get("settings", {})
        else:
            specs = spec.get("settings", {}) if group == "settings" else {}
        setting_name, _, sub = rest.partition(".")
        meta = specs.get(setting_name)
        if not slot and meta and not sub:
            return
    raise Refusal(msg("configure_unknown_id", key))


def read_answers(root: Path) -> dict:
    path = root / ANSWERS
    return load_json(path, msg("answers_broken", path)) if path.exists() else {"answers": {}}


def manifest_stale(root: Path, state: dict) -> bool:
    target = root / PROJECT
    return target.is_file() and sha256(target.read_bytes()) != state.get("manifest")


def stamped(state: dict, data: bytes, found: dict) -> None:
    state["manifest"], state["manifestKeys"] = sha256(data), sorted(found)


def imported(root: Path, state: dict, catalog: dict) -> None:
    answers, target = state.setdefault("answers", {}), root / PROJECT
    found = answers_from(load_json(target, msg("no_project", target)), catalog)
    for key in set(state.get("manifestKeys", [])) - set(found):
        answers.pop(key, None)
    for key, value in found.items():
        if answers.get(key, {}).get("value") != value:
            answers[key] = {"value": value, "by": "owner"}
    for key in [key for key in answers if key in TREE_ONLY or STAND.fullmatch(key)]:
        del answers[key]
    stamped(state, target.read_bytes(), found)


def followed(root: Path, catalog: dict) -> dict | None:
    state = read_answers(root) if (root / ANSWERS).is_file() else None
    if state is None or not manifest_stale(root, state):
        return None
    imported(root, state, catalog)
    return state


def write_answers(root: Path, state: dict) -> None:
    data = {"_": [msg("answers_note_1"), msg("answers_note_2")]}
    if state.get("manifest"):
        data["manifest"], data["manifestKeys"] = state["manifest"], state.get("manifestKeys", [])
    data["answers"] = dict(sorted(state["answers"].items()))
    if state.get("reopened"):
        data["reopened"] = dict(sorted(state["reopened"].items()))
    (root / ANSWERS).parent.mkdir(parents=True, exist_ok=True)
    (root / ANSWERS).write_text(json_text(data), encoding="utf-8", newline="\n")


def packed_decisions() -> dict:
    path = HERE / CONFIG
    return load_json(path, msg("json_broken", path, "-")).get("decisions", {}) if path.is_file() else {}


GLOSSARY_LEVEL = "modules.prose.extensions.vale.glossaryLevel"


def retired_level(answers: dict) -> None:
    level = answers.get(GLOSSARY_LEVEL, {})
    if level.get("value") == "error":
        level["value"] = "warning"


def migrate(answers: dict, reopened: dict, catalog: dict) -> None:
    for entry in answers.values():
        if entry.get("by") == "detected":
            entry["by"] = "owner"
    for key in [key for key in answers if key.startswith("apps.") and key.endswith(".architectureWaiver")]:
        entry = answers.pop(key)
        reason = entry.get("value", entry.get("raw"))
        waivers = answers.setdefault(key.removesuffix("architectureWaiver") + "waivers",
                                     {"value": {}, "by": entry.get("by", "owner")})
        if isinstance(reason, str) and reason.strip() and isinstance(waivers.get("value"), dict):
            waivers["value"].setdefault("architecture", reason)
    retired_level(answers)
    runners = answers.get("agents.runners", {})
    if isinstance(runners.get("value"), dict) and "agents.tools" not in answers:
        answers["agents.tools"] = {"by": runners.get("by", "owner"), "value": {
            name: {key: record[key] for key in ("allowedTools", "disallowedTools") if key in record}
            for name, record in runners["value"].items() if name in catalog["agents"]["tools"]["default"]
            and isinstance(record, dict)}}
    kinds = catalog["modules"]["ci-agent"]["extensions"]
    found = set()
    for module in (name for name, spec in catalog["modules"].items() if "ci-agent" in spec.get("requires", ())):
        entry = answers.get(f"modules.{module}", {})
        kind = entry.get("value")
        if kind not in kinds:
            continue
        found.add(kind)
        answers.setdefault("modules.ci-agent", {"value": kind, "by": entry.get("by", "owner")})
        entry["value"] = "on"
        auth = answers.pop(f"modules.{module}.extensions.{kind}.auth", None)
        if auth:
            answers.setdefault(f"modules.ci-agent.extensions.{kind}.auth", auth)
    if len(found) > 1:
        reopened["modules.ci-agent"] = answers.pop("modules.ci-agent")["value"]


def held(root: Path, answers: dict, reopened: dict, catalog: dict) -> None:
    manifest = root / PROJECT
    if not manifest.is_file():
        return
    project = load_json(manifest, msg("json_broken", manifest, "-"))
    for key, value in answers_from(project, catalog).items():
        if key.startswith("apps.") and key not in answers and key not in reopened:
            answers[key] = {"value": value, "by": "owner"}


def tree_ids(catalog: dict, root: Path, answers: dict) -> set[str]:
    session = Session(catalog, root, json.loads(json.dumps(answers)), inferring=True, settled=True)
    try:
        configured(session)
    except Pending:
        pass
    return session.asked


def settle(root: Path, given: dict | None = None, change: bool = False) -> tuple[Question | None, list[str]]:
    given = dict(given or {})
    catalog = load_catalog()
    state = read_answers(root)
    answers, reopened = state.setdefault("answers", {}), state.setdefault("reopened", {})
    existing = (root / PROJECT).is_file()
    migrate(answers, reopened, catalog)
    held(root, answers, reopened, catalog)
    for entries in (answers, reopened):
        for key in list(entries):
            try:
                known_id(key, catalog)
            except Refusal:
                del entries[key]
    if manifest_stale(root, state):
        imported(root, state, catalog)
        retired_level(answers)
    installed = load_json(root / INSTALLED_CATALOG, "") if (root / INSTALLED_CATALOG).is_file() else {}
    manifest = modules_of(load_json(root / PROJECT, "")) if existing else {}
    for key, value in CORE_BEFORE_MODULES.items():
        name = key.split(".")[1]
        older = installed and name not in installed.get("modules", {}) or existing and name not in manifest
        if older and key not in answers and key not in reopened:
            answers[key] = {"value": value, "by": "owner"}
            answers.pop(EXTRAS, None)
    packed = packed_decisions()
    for key, value in packed.items():
        if key not in answers and key not in reopened:
            answers[key] = {"value": value, "by": PACKED}
    if change:
        for key in tree_ids(catalog, root, answers) & set(answers):
            entry = answers.pop(key)
            reopened[key] = entry.get("value", entry.get("raw"))
    for key, value in given.items():
        known_id(key, catalog)
        answers[key] = {"raw": value, "by": "owner"}
        reopened.pop(key, None)
    session = Session(catalog, root, answers, set(given), reopened=reopened,
                      inferring=(existing or bool(packed)) and not reopened, settled=existing and not reopened)
    pending, project, problems = None, None, []
    try:
        project = configured(session)
    except Pending as stop:
        pending = stop.question
    if project is not None:
        target, text = root / PROJECT, json_text(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_text(encoding="utf-8") != text:
            target.write_text(text, encoding="utf-8", newline="\n")
        stamped(state, text.encode("utf-8"), answers_from(project, catalog))
        problems = validate(project, root, catalog)
        reopened.clear()
    write_answers(root, state)
    return pending, problems
