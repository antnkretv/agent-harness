from __future__ import annotations

import json
import os
import posixpath
import re
from pathlib import Path, PurePosixPath

from .catalog import (
    GIT,
    load_methodology,
    app_shape,
    shape_problems,
    branch_problems,
    enabled,
    formerly,
    found_files,
    ignored_found,
    is_on,
    load_catalog,
    lookup,
    manifest_defaults,
    manifest_place,
    modules_of,
    package_scripts,
    unmet,
    validate,
)
from .documents import json_text
from .questions import (
    MISSING,
    PACKED,
    Pending,
    Question,
    Session,
    choice_answers,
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
from .render import node_wiring, style_blind
from .resources import (
    APP_FIELDS,
    BRANCH,
    CONFIG,
    DOTNET_SDK,
    DOCS,
    HERE,
    INSTALLED_CATALOG,
    IDENTITY,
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
    STACKS_WITH_ADAPTER,
    git,
    load_json,
    msg,
    payload_module,
    slug,
)

IGNORED = "ignored"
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
CODEX, AGENT = "codex", "agent"
REVIEW, DEVELOPED = "ci/review", ("ci/issue", "ci/alerts")
STAND_LIST = "modules.stands.extensions.mcp-stand.settings.list"
SCRIPTS_FIRST = ("check", "test", "lint")
ROLE_SCRIPTS = {"format": ("format:check",), "lint": ("lint",), "architecture": ("lint:architecture",), "test": ("test", "test:unit")}
DOTNET_ROLES = {"lint": "dotnet format style {solution} --verify-no-changes", "analyze": "dotnet build {solution} -c Release",
                "test": "dotnet test {solution} -c Release"}
DOTNET_FORMAT = "dotnet csharpier check ."
DOTNET_TOOLS = ".config/dotnet-tools.json"


def configured(s: Session) -> dict:
    origin = origin_parts(s.root)
    identity = identity_of(s)
    forge = forge_of(s, origin)
    tracker_of(s, forge)
    agents = s.ask(module_question(s, "modules.agents", "agents", "multi", s.catalog["modules"]["agents"]["default"]))
    ci = s.catalog["modules"]["ci"]["extensions"]
    for name, meta in ci.items():
        if "question" in meta:
            s.ask(yesno(manifest_place(f"ci/{name}"), meta["question"], OFF))
    installed = installed_paths(s.root)
    review = [REVIEW] if module_on(s, REVIEW) else []
    ci_agent(s, agents, review, ci["review"]["settings"][AGENT]["question"], installed)
    apps = apps_of(s, identity["project"]["name"])
    extras_of(s, apps, review, agents, installed)
    s.pick("modules.ci", [name for name in ci if module_on(s, f"ci/{name}")] or OFF)
    modules = module_entries(s, apps, forge)
    specs = s.catalog[GIT]["extensions"][forge].get("settings", {})
    identity[GIT]["extensions"] = {forge: {"settings": holder_settings(s, f"{GIT}.extensions.{forge}.settings", specs,
                                                                     enabled({"modules": modules}) | {f"{GIT}/{forge}"})}}
    own = {key: s.value(key, object_parser, {}, decision=False) for key in OWN_SECTIONS}
    project = {**identity, "docs": docs_entries(s), "ignored": s.value(IGNORED, docs_list, ignored_found(s.root, {"apps": apps}, s.catalog), decision=False),
               **({"apps": apps} if apps else {}), "modules": modules}
    rules = rule_entries(s, enabled(project), own.pop("rules"))
    return {**project, **({"rules": rules} if rules else {}), **{key: value for key, value in own.items() if value}}


def installed_paths(root: Path | None) -> frozenset[str]:
    target = root / PROJECT if root is not None else None
    return enabled(load_json(target, msg("no_project", target))) if target is not None and target.is_file() else frozenset()


def agent_key(path: str) -> str:
    return f"{manifest_place(path)}.settings.{AGENT}"


def ci_agent(s: Session, agents: list[str], chosen: list[str], question: str, installed: frozenset[str]) -> None:
    if not chosen:
        return
    keys = [agent_key(path) for path in chosen]
    if not installed.intersection(chosen):
        for key in keys:
            if key not in s.incoming:
                s.answers.pop(key, None)
    titles = [option(agent, s.catalog["modules"]["agents"]["extensions"][agent]["title"]) for agent in agents]
    value = s.ask(Question(keys[0], "single", question, titles, agents[0], one_of(agents)))
    for key in keys[1:]:
        if key not in s.incoming and (keys[0] in s.incoming or s.stored(key, one_of(agents)) is MISSING):
            s.pick(key, value)


def rule_entries(s: Session, paths: frozenset[str], given: dict) -> dict:
    found, known = {}, set(manifest_defaults().kit_gates(load_methodology(), s.catalog))
    for rule in load_methodology()["rules"]:
        entry = given.get(rule["id"]) if isinstance(given.get(rule["id"]), dict) else {}
        settings = manifest_defaults().setting_defaults(rule.get("settings") or {}, paths)
        own = {key: value for key, value in (entry.get("settings") if isinstance(entry.get("settings"), dict) else {}).items()
               if key in (rule.get("settings") or {})}
        found[rule["id"]] = {**entry, "enabled": entry.get("enabled") is not False,
                             **({"settings": {**settings, **own}} if settings or own else {})}
    return {**found, **{name: entry for name, entry in given.items()
                        if name not in known and isinstance(entry, dict) and (entry.get("gate") or entry.get("command"))}}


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
    base = s.ask(Question("git.settings.baseBranch", "text", msg("q_base_branch"), [], "develop", matching(BRANCH)))

    def release_branch(raw) -> str:
        value = matching(BRANCH)(raw)
        problems = branch_problems(base, value)
        if problems:
            raise ValueError(problems[0])
        return value

    release = s.ask(Question("git.settings.releaseBranch", "text", msg("q_release_branch"), [], "master", release_branch))
    return {"project": {"name": name}, GIT: {"settings": {"baseBranch": base, "releaseBranch": release}}}


def forge_of(s: Session, origin: dict) -> str:
    spec = s.catalog[GIT]
    names = list(spec["extensions"])
    host = origin.get("host", "")
    forge = HOSTS.get(host)
    if forge is None:
        guess = next((name for name in names if host and spec["extensions"][name].get("origin", "-") in host), names[0])
        forge = s.ask(Question(GIT, "single", spec["question"],
                               [option(name, spec["extensions"][name]["title"]) for name in names], guess, one_of(names)))
    else:
        derive(s, GIT, forge)
        stored = answered(s, GIT)
        forge = stored if stored in names else forge
    where = f"{GIT}.extensions.{forge}.settings"
    if origin.get("path"):
        derive(s, f"{where}.{'repo' if forge == 'github' else 'project'}", origin["path"])
        derive(s, f"{where}.url", "https://github.com" if host == "github.com" else origin["server"])
    return forge


def tracker_of(s: Session, forge: str) -> None:
    spec = s.catalog["modules"]["tracker"]
    names = [name for name, meta in spec["extensions"].items() if not unmet(meta, frozenset({f"{GIT}/{forge}"}))]
    options = [option(name, spec["extensions"][name]["title"]) for name in names] + [option(OFF, msg("option_no"))]
    tracker = s.ask(Question("modules.tracker", "single", spec["question"], options, OFF, one_of([*names, OFF])))
    if tracker != OFF and s.root is not None:
        asked_settings(s, "tracker", [tracker])


def asked_settings(s: Session, module: str, chosen: list[str]) -> None:
    spec = s.catalog["modules"][module]
    for key, meta in spec.get("settings", {}).items():
        if "question" in meta:
            setting_ask(s, module, "", key)
    for extension in chosen:
        for key, meta in spec.get("extensions", {}).get(extension, {}).get("settings", {}).items():
            if "question" in meta and key != AGENT:
                setting_ask(s, module, extension, key)


def setting_ask(s: Session, module: str, extension: str, key: str):
    spec = s.catalog["modules"][module]
    meta = spec["extensions"][extension]["settings"][key] if extension else spec["settings"][key]
    holder = f"modules.{module}.extensions.{extension}.settings" if extension else f"modules.{module}.settings"
    ident = f"{holder}.{key}"
    parse = setting_parser(holder, key, meta)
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


def folder_of(path: str) -> str:
    return posixpath.dirname(path) or "."


def contains(folder: str, path: str) -> bool:
    return folder == "." or path == folder or path.startswith(folder + "/")


def solution_home(root: Path | None, solution: str) -> str:
    folders = [folder_of(solution)]
    if root is not None:
        try:
            projects = payload_module("dotnet_sdk", DOTNET_SDK).solution_projects(root / solution)
        except (OSError, ValueError, SyntaxError):
            projects = []
        top = root.resolve()
        folders += [Path(os.path.relpath(project.parent, top)).as_posix() for project in projects
                    if project.resolve().is_relative_to(top)]
    common = posixpath.commonpath([posixpath.normpath(folder) for folder in folders])
    return common if common not in ("", ".") else "."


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
            apps.append(app)
    return apps


def solution_of(s: Session, app: dict, solutions: list[str]) -> str | None:
    stored = app.get("solution", MISSING)
    inside = [path for path in solutions if contains(app["path"], folder_of(path)) or contains(folder_of(path), app["path"])]
    if stored is not MISSING and stored in inside:
        return stored
    return (inside or [None])[0]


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
    selected = [("dotnet", folder, path) for path in chosen_solutions for folder in linked.get(path, [solution_home(s.root, path)])] \
        + [("node", path, "") for path in chosen_packages]
    keys = {(stack, path) for stack, path, _ in selected}
    keys |= {("dotnet", app["path"]) for app in known if app["stack"] == "dotnet" and not solution_of(s, app, solutions)}
    apps = [app for app in known if app["stack"] not in STACKS_WITH_ADAPTER or (app["stack"], app["path"]) in keys]
    for app in apps:
        if app["stack"] == "dotnet" and (found := solution_of(s, app, solutions)):
            app["solution"] = found
    taken = {app["id"] for app in apps}
    for stack, path, solution in selected:
        if any((app["stack"], app["path"]) == (stack, path) for app in apps):
            continue
        name = app_id(posixpath.splitext(posixpath.basename(solution))[0] if stack == "dotnet" else path, project, stack, taken)
        taken.add(name)
        app = {"id": name, "path": path, "stack": stack, **({"solution": solution} if stack == "dotnet" else {})}
        for key in APP_FIELDS:
            if key not in app and (found := s.stored(f"apps.{name}.{key}", APP_PARSERS.get(key, optional_text))) not in (MISSING, "", None, [], {}):
                app[key] = found
        apps.append(app)
    placed = {app["id"] for app in apps}
    stray = sorted({key.split(".")[1] for key in s.incoming if key.startswith("apps.") and key.count(".") == 2
                    and key.split(".")[1] not in placed})
    if stray:
        needed = [key for name in stray for key in ("apps", f"apps.{name}.path", f"apps.{name}.stack")
                  if key not in s.incoming]
        raise Refusal(msg("configure_app_stray", ", ".join(stray), ", ".join(dict.fromkeys(needed or ["apps"]))))
    for app in known:
        if app not in apps:
            for key in APP_FIELDS:
                s.answers.pop(f"apps.{app['id']}.{key}", None)
    for app in apps:
        for key in APP_FIELDS:
            if key in app:
                s.answers[f"apps.{app['id']}.{key}"] = s.answers.get(f"apps.{app['id']}.{key}") or {"value": app[key], "by": "owner"}
        if app["stack"] == "node" and "analyze" not in app.get("entries", {}):
            app["entries"] = {**app.get("entries", {}), "analyze": build_script(s, app["id"], app["path"])}
        if entries := proposed_entries(s.root, app):
            app["entries"] = entries
            s.answers[f"apps.{app['id']}.entries"] = {"value": entries, "by": "owner"}
    s.pick("apps", [app["id"] for app in apps])
    return apps


def proposed_entries(root: Path | None, app: dict) -> dict:
    if app["stack"] == "node":
        scripts = package_scripts(root / app["path"] / "package.json") or {} if root else {}
        found = {role: {"command": f"npm run {script}"} for role, names in ROLE_SCRIPTS.items()
                 if (script := next((name for name in names if name in scripts), ""))}
    elif app["stack"] == "dotnet" and app.get("solution"):
        folder = folder_of(app["solution"])
        own = {} if folder == app["path"] else {"cwd": folder}
        found = {role: {"command": template.format(solution=posixpath.basename(app["solution"])), **own}
                 for role, template in DOTNET_ROLES.items()}
        if root and local_formatter(root, folder):
            found["format"] = {"command": DOTNET_FORMAT, **own}
        if root and style_blind(root, folder):
            del found["lint"]
    else:
        found = {}
    gates = (load_catalog()["stacks"].get(app["stack"]) or {}).get("roles", {})
    for role, gate in gates.items():
        found[role] = {**found.get(role, {}), "gate": gate}
    defaults = lambda role: {"enabled": True, **({"gate": gates[role]} if role in gates else {})}
    entries = {role: entry | {key: value for key, value in defaults(role).items() if key not in entry}
               for role, entry in app.get("entries", {}).items()}
    added = {role: {"enabled": True, **entry} for role, entry in found.items() if role not in entries}
    if "architecture" in added and app["stack"] == "node" and root is not None and not node_wiring(root, app["path"])[0]:
        added["architecture"]["enabled"] = False
    missing = {role: {"enabled": False} for role in manifest_defaults().ROLES.split("|") if role not in entries and role not in added}
    return {**entries, **added, **missing}


def local_formatter(root: Path, folder: str) -> bool:
    for step in (folder, *(str(parent) for parent in PurePosixPath(folder).parents)):
        try:
            tools = json.loads((root / step / DOTNET_TOOLS).read_text(encoding="utf-8")).get("tools")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(tools, dict) and "csharpier" in tools:
            return True
    return False


def build_script(s: Session, name: str, path: str) -> dict:
    scripts = list(package_scripts(s.root / path / "package.json") or {})
    if not scripts:
        return {"enabled": False}
    default = next((script for script in scripts if script.split(":")[0] == "build"), None) \
        or next((script for script in SCRIPTS_FIRST if script in scripts), scripts[0])
    return {"command": "npm run " + s.ask(Question(f"apps.{name}.build", "single", msg("q_app_build", path),
                                                   [option(script, script) for script in scripts], default, one_of(scripts)))}


def app_id(path: str, project: str, stack: str, taken: set[str]) -> str:
    base = re.sub(r"^[^a-z0-9]+|-+$", "", slug(posixpath.basename(path) if path != "." else project)) or "app"
    for name in (base, f"{base}-{stack}", *(f"{base}-{index}" for index in range(2, 100))):
        if name not in taken and name not in SERVICE_AREAS:
            return name
    raise Refusal(msg("configure_app_id", path))


def answered(s: Session, key: str):
    entry = s.answers.get(key, {})
    return entry.get("value", entry.get("raw"))


def module_on(s: Session, name: str) -> bool | None:
    entry = s.answers.get(manifest_place(name))
    if entry is None:
        return None
    value = answered(s, manifest_place(name))
    return value not in (OFF, [OFF]) and value != "" and value is not None


def extras_of(s: Session, apps: list[dict], review: list[str], agents: list[str], installed: frozenset[str]) -> list[str]:
    catalog = manifest_defaults().catalog_specs(s.catalog)
    paths = set(enabled({"apps": apps})) | ({"tracker"} if module_on(s, "tracker") else set())
    for name, key in ((GIT, GIT), ("tracker", "modules.tracker")):
        value = answered(s, key)
        if isinstance(value, str) and value != OFF:
            paths.add(f"{name}/{value}")
    paths = frozenset(paths)
    reachable, names = paths | frozenset(s.catalog["extras"]), []
    for name in s.catalog["extras"]:
        if not unmet(catalog[name], reachable):
            names.append(name)
        elif module_on(s, name):
            raise Refusal(requires_text(name, unmet(catalog[name], paths)))
    given = {name: bool(module_on(s, name)) for name in names if manifest_place(name) in s.incoming}
    if EXTRAS in s.reopened:
        s.reopened[EXTRAS] = with_given(s.reopened[EXTRAS], given)
        if problem := unmet_extras(catalog, [name for name in s.reopened[EXTRAS] if name in names], paths):
            raise Refusal(problem)
    known = [module_on(s, name) for name in names]
    default = [name for name, on in zip(names, known) if on is None and catalog[name].get("default")]
    inferred = [name for name, on in zip(names, known) if on] + default or [NONE] if any(on is not None for on in known) else None
    picked = s.ask(Question(EXTRAS, "multi", msg("q_extras"), [option(name, catalog[name].get("item") or catalog[name]["title"])
                                                              for name in names]
                            + [option(NONE, msg("option_nothing"))], default or [NONE], extras_parser(catalog, names, paths)),
                   inferred=inferred)
    clash = [name for name, on in given.items() if on != (name in picked)]
    if clash and EXTRAS in s.incoming:
        raise Refusal(msg("configure_extras_clash", ", ".join(map(manifest_place, clash)), EXTRAS))
    chosen = [name for name in names if given.get(name, name in picked)]
    if problem := unmet_extras(catalog, chosen, paths):
        raise Refusal(problem)
    developed = [path for path in DEVELOPED if path in chosen]
    ci_agent(s, agents, developed, catalog[DEVELOPED[0]]["settings"][AGENT]["question"], installed)
    if CODEX in {answered(s, agent_key(path)) for path in [*review, *developed]}:
        setting_ask(s, "agents", CODEX, "auth")
    for name in s.catalog["extras"]:
        module, _, extension = name.partition("/")
        if name not in chosen:
            s.pick(manifest_place(name), OFF)
        elif extension:
            s.pick(manifest_place(name), ON)
            asked_settings(s, module, [extension])
        elif "question" in catalog[name]:
            spec = catalog[name]
            members = [item for item, meta in spec["extensions"].items() if not unmet(meta, frozenset(paths))]
            value = s.ask(module_question(s, f"modules.{name}", name, "multi", spec.get("default"), members))
            asked_settings(s, name, value)
        elif name == "stands":
            stands_of(s)
        else:
            members = list(catalog[name].get("extensions", {}))
            multi = catalog[name].get("select", {}).get("max") is None
            kept = answered(s, f"modules.{name}") if module_on(s, name) else None
            s.pick(f"modules.{name}", kept if kept is not None else members if multi else members[0] if members else ON)
            asked_settings(s, name, members)
    return chosen


def requires_text(name: str, missing: list[str]) -> str:
    return msg("configure_requires", manifest_place(name), ", ".join(map(manifest_place, missing)), manifest_place(name))


def unmet_extras(catalog: dict, chosen: list[str], paths: frozenset[str]) -> str | None:
    found = [(name, missing) for name in chosen if name != NONE and (missing := unmet(catalog[name], paths | frozenset(chosen)))]
    return requires_text(*found[0]) if found else None


def extras_parser(catalog: dict, names: list[str], paths: frozenset[str]):
    strict = module_parser([*names, NONE], 1, None, True)

    def parse(raw) -> list[str]:
        picked = strict(raw)
        if problem := unmet_extras(catalog, picked, paths):
            raise ValueError(problem)
        return picked
    return parse


def with_given(raw, given: dict[str, bool]) -> list[str]:
    kept = [name for name in listed(raw) if name != NONE and given.get(name, True)]
    added = kept + [name for name, on in given.items() if on and name not in kept]
    return added or [NONE]


def stands_of(s: Session) -> None:
    holder = "modules.stands.extensions.mcp-stand.settings"
    found = s.stored(STAND_LIST, setting_parser(holder, "list", s.catalog["modules"]["stands"]["extensions"]["mcp-stand"]["settings"]["list"]))
    known = [] if found is MISSING else found
    if STAND_LIST in s.incoming and any(STAND.fullmatch(key) for key in s.incoming):
        raise Refusal(msg("configure_stands_clash", STAND_LIST))
    if known and STAND_LIST in s.incoming:
        s.pick("modules.stands", "mcp-stand")
        s.pick(STAND_LIST, known)
        return
    records, number = [], 1
    while True:
        old = known[number - 1] if number <= len(known) else {}
        name = s.ask(Question(f"stand.{number}.name", "text", msg("q_stand_name"), [], None, present), inferred=old.get("name"))
        url = s.ask(Question(f"stand.{number}.url", "text", msg("q_stand_url"), [], None, matching(r"https?://\S+")),
                    inferred=old.get("url"))
        records.append({"name": name, "url": url})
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


def docs_entries(s: Session) -> dict:
    return s.value("docs", object_parser, {}, decision=False)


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


def module_entries(s: Session, apps: list[dict], forge: str) -> dict:
    entries: dict = {}
    chosen: dict[str, list[str]] = {}
    for name in s.catalog["order"]:
        spec = s.catalog["modules"][name]
        paths = enabled({"modules": entries, "apps": apps}) | {f"{GIT}/{forge}"}
        if unmet(spec, paths):
            continue
        values, multi, bounds = choice_values(name, spec, paths)
        default = [item for item in spec.get("default", []) if item in values] if spec.get("required") else []
        default = default or ([OFF] if OFF in values else [values[0]])
        picked = s.value(f"modules.{name}", lenient(name, spec, values, multi, bounds), default if multi else default[0])
        picked = picked if isinstance(picked, list) else [picked]
        if OFF in picked:
            if own_off(s, f"modules.{name}"):
                entries[name] = {"enabled": False, **own_reason(s, f"modules.{name}")}
            continue
        s.answers.pop(f"modules.{name}.enabled", None)
        chosen[name] = [extension for extension in spec.get("extensions", {}) if extension in picked]
        entries[name] = {"enabled": True, "extensions": {extension: {"enabled": True} for extension in chosen[name]}}
    paths = enabled({"modules": entries, "apps": apps}) | {f"{GIT}/{forge}"}
    for name, members in chosen.items():
        spec = s.catalog["modules"][name]
        entries[name] = {"enabled": True, **module_settings(s, name, spec, members, paths)}
        for extension in spec.get("extensions", {}):
            if extension not in members and own_off(s, f"modules.{name}.extensions.{extension}"):
                entries[name].setdefault("extensions", {})[extension] = {
                    "enabled": False, **own_reason(s, f"modules.{name}.extensions.{extension}")}
    return entries


def off_flag(raw) -> bool:
    if raw is False or raw == "false":
        return False
    raise ValueError(msg("answer_not_option", raw, "false"))


def own_off(s: Session, holder: str) -> bool:
    return s.value(f"{holder}.enabled", off_flag, MISSING, decision=False) is False


def own_reason(s: Session, holder: str) -> dict:
    reason = s.value(f"{holder}.reason", str, MISSING, decision=False)
    return {"reason": reason} if isinstance(reason, str) and reason.strip() else {}


def holder_settings(s: Session, prefix: str, specs: dict, paths: frozenset[str]) -> dict:
    values = {}
    for key, meta in manifest_defaults().settings_in_force(specs, paths).items():
        found = s.value(f"{prefix}.{key}", setting_parser(prefix, key, meta), meta.get("default", MISSING),
                        decision=meta["kind"] == "decision")
        if found is not MISSING and not (found == "" and meta["kind"] == "fact" and "default" not in meta):
            values[key] = manifest_defaults().owned_value(meta, found, paths)
    return values


def module_settings(s: Session, name: str, spec: dict, chosen: list[str], paths: frozenset[str]) -> dict:
    own = holder_settings(s, f"modules.{name}.settings", spec.get("settings", {}), paths)
    entry = {"settings": own} if own else {}
    if chosen:
        entry["extensions"] = {}
        for extension in chosen:
            values = holder_settings(s, f"modules.{name}.extensions.{extension}.settings",
                                     spec["extensions"][extension].get("settings", {}), paths)
            entry["extensions"][extension] = {"enabled": True, **({"settings": values} if values else {})}
    return entry


def app_parser(field: str):
    def parse(raw) -> dict:
        value = {} if raw in ("", None) else object_parser(raw)
        problems = shape_problems(value, app_shape(field), field)
        if problems:
            raise ValueError(problems[0])
        return value
    return parse


APP_PARSERS = {"path": matching(r"[^\s/][^\s]*"), "stack": one_of(list(KNOWN_STACKS)),
               "entries": app_parser("entries"), "configs": docs_list, "uses": docs_list}


def holder_answers(prefix: str, holder: dict) -> dict:
    found = {f"{prefix}.settings.{key}": value for key, value in (holder.get("settings") or {}).items()}
    if holder.get("enabled") is False:
        found[f"{prefix}.enabled"] = False
        if isinstance(holder.get("reason"), str):
            found[f"{prefix}.reason"] = holder["reason"]
    return found


def git_answers(project: dict) -> dict:
    holder = project.get(GIT) if isinstance(project.get(GIT), dict) else {}
    found = {f"{GIT}.settings.{key}": value for key, value in (holder.get("settings") or {}).items()}
    extensions = holder.get("extensions") if isinstance(holder.get("extensions"), dict) else {}
    for name, entry in extensions.items():
        found[GIT] = name
        found.update(holder_answers(f"{GIT}.extensions.{name}", entry if isinstance(entry, dict) else {}))
    return found


def answers_from(project: dict, catalog: dict, installed: frozenset[str] = frozenset()) -> dict:
    found: dict = {}
    modules = modules_of(project)
    found.update({key: lookup(project, key) for key in IDENTITY if lookup(project, key) is not None})
    found.update(git_answers(project))
    docs = project.get("docs") if isinstance(project.get("docs"), dict) else {}
    if changed := {key: value for key, value in docs.items() if DOCS.get(key) != value}:
        found["docs"] = changed
    if isinstance(project.get(IGNORED), list):
        found[IGNORED] = project[IGNORED]
    found.update({key: project[key] for key in OWN_SECTIONS if isinstance(project.get(key), dict) and project[key]})
    paths = enabled(project)
    for name, spec in catalog["modules"].items():
        entry = modules.get(name)
        found.update({manifest_place(f"{name}/{extension}"): ON if f"{name}/{extension}" in paths else OFF
                      for extension, meta in spec.get("extensions", {}).items()
                      if ("question" in meta or f"{name}/{extension}" in catalog["extras"]) and (isinstance(entry, dict) or name in installed)})
        if not isinstance(entry, dict):
            if name in installed and not unmet(spec, paths):
                found[f"modules.{name}"] = OFF
            continue
        found.update(holder_answers(f"modules.{name}", entry))
        extensions = {formerly(spec).get(extension, extension): holder
                      for extension, holder in (entry.get("extensions") if isinstance(entry.get("extensions"), dict) else {}).items()}
        for extension, holder in extensions.items():
            if isinstance(holder, dict):
                found.update(holder_answers(f"modules.{name}.extensions.{extension}", holder))
        if not is_on(entry):
            found[f"modules.{name}"] = OFF
            continue
        found.update(choice_answers(name, spec, [extension for extension, holder in extensions.items() if is_on(holder)]))
    apps = [app for app in project.get("apps", []) if isinstance(app, dict) and isinstance(app.get("id"), str)]
    if isinstance(project.get("apps"), list):
        found["apps"] = [app["id"] for app in apps]
    for app in apps:
        found.update({f"apps.{app['id']}.{key}": app[key] for key in APP_FIELDS if key in app})
    return found


def known_id(key: str, catalog: dict) -> None:
    parts = key.split(".")
    if key in ("apps", "docs", IGNORED, GIT, *TREE_ONLY, *OWN_SECTIONS) or key in IDENTITY or STAND.fullmatch(key):
        return
    if parts[0] == "apps" and len(parts) == 3 and NAME.match(parts[1]) and parts[2] in (*APP_FIELDS, "build"):
        return
    spec = catalog["modules"].get(parts[1]) if parts[0] == "modules" and len(parts) > 1 else catalog[GIT] if parts[0] == GIT else None
    rest = parts[2:] if parts[0] == "modules" else parts[1:]
    if spec is not None and parts[0] == "modules" and not rest and any(
            "question" in meta or f"{parts[1]}/{name}" in catalog["extras"] for name, meta in spec.get("extensions", {}).items()):
        raise Refusal(msg("configure_unknown_id", key))
    if spec is not None and rest[:1] == ["extensions"] and len(rest) > 1:
        spec, rest = spec.get("extensions", {}).get(rest[1]), rest[2:]
    if spec is not None and (not rest or rest == ["enabled"]
                             or len(rest) == 2 and rest[0] == "settings" and rest[1] in spec.get("settings", {})):
        return
    raise Refusal(msg("configure_unknown_id", key))


def owned(root: Path, catalog: dict) -> dict:
    target = root / PROJECT
    if not target.is_file():
        return {}
    installed = root / INSTALLED_CATALOG
    known = frozenset(load_json(installed, msg("no_kit", installed)).get("modules", {})) if installed.is_file() else frozenset()
    found = answers_from(load_json(target, msg("no_project", target)), catalog, known)
    return {key: {"value": value, "by": "owner"} for key, value in found.items()
            if key not in TREE_ONLY and not STAND.fullmatch(key)}


def packed_decisions() -> dict:
    path = HERE / CONFIG
    return load_json(path, msg("json_broken", path, "-")).get("decisions", {}) if path.is_file() else {}


def tree_answers(catalog: dict, root: Path, answers: dict) -> dict:
    session = Session(catalog, root, json.loads(json.dumps(answers)), inferring=True, settled=True)
    try:
        configured(session)
    except Pending:
        pass
    return {key: answered(session, key) for key in session.asked if key in session.answers}


def settle(root: Path, given: dict, change: bool, state: dict) -> tuple[Question | None, list[str]]:
    given = dict(given)
    catalog = load_catalog()
    if "answers" not in state:
        state["answers"] = owned(root, catalog)
    answers, reopened, incoming = state["answers"], state.setdefault("reopened", {}), state.setdefault("incoming", set())
    existing = (root / PROJECT).is_file()
    packed = packed_decisions()
    for key, value in packed.items():
        if key not in answers and key not in reopened:
            answers[key] = {"value": value, "by": PACKED}
    if change:
        for key, value in tree_answers(catalog, root, answers).items():
            answers.pop(key, None)
            reopened[key] = value
    for key, value in given.items():
        known_id(key, catalog)
        answers[key] = {"raw": value, "by": "owner"}
        reopened.pop(key, None)
        incoming.add(key)
    settled = state.setdefault("settled", existing and not reopened)
    session = Session(catalog, root, answers, incoming, reopened=reopened,
                      inferring=(existing or bool(packed)) and not reopened, settled=settled)
    pending, project, problems = None, None, []
    try:
        project = configured(session)
    except Pending as stop:
        pending = stop.question
    if project is not None:
        problems = validate(project, root, catalog)
        target, text = root / PROJECT, json_text(project)
        if not problems and (not target.is_file() or target.read_text(encoding="utf-8") != text):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        reopened.clear()
    return pending, problems
