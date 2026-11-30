from __future__ import annotations

import json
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
    pack_skills,
    shipped_skills,
    unmet,
    validate,
)
from .documents import json_text
from .questions import (
    PACKED,
    DEFAULTS,
    MISSING,
    SUMMARIES,
    Pending,
    Question,
    Session,
    app_check,
    choice_answers,
    choice_groups,
    choice_question,
    decision_question,
    docs_list,
    fact_question,
    listed,
    listed_question,
    matching,
    object_parser,
    one_of,
    option,
    optional_text,
    present,
    setting_parser,
    summary_question,
)
from .resources import (
    ANSWERS,
    APP_FIELDS,
    BRANCH,
    BRANCH_CONVENTIONS,
    CONFIG,
    DOCS,
    DOCS_ASKED,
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
    SHAPES,
    SIDES,
    STACKS_WITH_ADAPTER,
    app_roles,
    git,
    load_json,
    msg,
    sha256,
    slug,
)

DEFAULT_SHAPE = "backend"
CORE_BEFORE_MODULES = {"modules.check-text": ["docs", "text-registry", "code-comments"], "modules.test-usefulness": ON}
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


def origin_extension(s: Session, extensions: dict, values: list[str]) -> str:
    host = origin_parts(s.root).get("host", "")
    picked = [name for name in values if extensions.get(name, {}).get("origin") and extensions[name]["origin"] in host]
    return picked[0] if len(picked) == 1 else ""


def folder_name(root: Path | None) -> str:
    if root is None:
        return "project"
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    clone = Path(common) if common else None
    return clone.parent.name if clone is not None and clone.name == ".git" else root.name


def configured(s: Session) -> dict:
    shape = s.ask(shape_question(s))
    identity = None if s.decisions else identity_of(s)
    modules = module_entries(s, SHAPES[shape])
    agents = agent_entries(s)
    if s.decisions:
        return {"modules": modules, "agents": agents}
    own = {key: s.value(key, object_parser, {}) for key in OWN_SECTIONS}
    return {"_": [msg("project_note_1"), msg("project_note_2")], **identity,
            "docs": docs_entries(s, modules), "agents": agents, "apps": app_entries(s, modules), "modules": modules,
            **{key: value for key, value in own.items() if value}}


def agent_entries(s: Session) -> dict:
    return {key: s.ask(decision_question(f"agents.{key}", "agents", meta,
                                        setting_parser("agents", key, meta), meta["default"]))
            for key, meta in s.catalog["agents"].items()}


def docs_entries(s: Session, modules: dict) -> dict:
    docs = {**json.loads(json.dumps(DOCS)), **s.value("docs", object_parser, {})}
    shipped = shipped_skills(s.catalog)
    for key, texts in DOCS_ASKED.items():
        current = own_skills(docs.get(key, []), shipped) if key == "vendoredSkills" else docs.get(key, [])
        text, rule = texts()
        docs[key] = s.ask(Question(f"docs.{key}", "text", text, [], list(current) if isinstance(current, list) else [],
                                   "", rule, docs_list))
    paths = enabled({"modules": modules})
    docs["vendoredSkills"] = own_skills(docs["vendoredSkills"], shipped) + sorted(
        name for path, names in pack_skills(s.catalog).items() if path in paths for name in names)
    return docs


def own_skills(names, shipped: frozenset[str]):
    return [name for name in names if name not in shipped] if isinstance(names, list) else names


def shape_question(s: Session) -> Question:
    options = [option("fullstack", msg("shape_fullstack"), msg("shape_fullstack_note")),
               option("backend", msg("shape_backend"), msg("shape_backend_note")),
               option("frontend", msg("shape_frontend"), msg("shape_frontend_note"))]
    return Question("shape", "single", msg("q_shape"), options, DEFAULT_SHAPE, parse=one_of(list(SHAPES)), decision=True,
                    batch=DEFAULTS, catalog=True, catalog_value=DEFAULT_SHAPE)


def identity_of(s: Session) -> dict:
    name = s.ask(Question("project.name", "text", msg("q_project_name"), [], folder_name(s.root),
                          msg("why_folder", folder_name(s.root)), parse=matching(PROJECT_NAME)))
    prefix = s.ask(Question("project.gitConfigPrefix", "text", msg("q_git_prefix"), [], slug(name).strip("-"),
                            msg("why_slug", name), parse=matching(GIT_PREFIX)))
    base = s.ask(Question("git.baseBranch", "text", msg("q_base_branch"), [], "develop", parse=matching(BRANCH)))

    def release_branch(raw) -> str:
        value = matching(BRANCH)(raw)
        problems = branch_problems(base, value)
        if problems:
            raise ValueError(problems[0])
        return value

    release = s.ask(Question("git.releaseBranch", "text", msg("q_release_branch"), [], "master", parse=release_branch))
    convention = s.ask(Question("git.branchConvention", "single", msg("q_branch_convention"),
                                [option("conventional", msg("convention_conventional"), msg("convention_conventional_note")),
                                 option("gitflow", msg("convention_gitflow"), msg("convention_gitflow_note"))],
                                BRANCH_CONVENTIONS[0], parse=one_of(list(BRANCH_CONVENTIONS)), decision=True))
    git_entry = {"baseBranch": base, "releaseBranch": release, "branchConvention": convention}
    return {"project": {"name": name, "gitConfigPrefix": prefix}, "git": git_entry}


def module_entries(s: Session, sides: tuple[str, ...]) -> dict:
    entries: dict = {}
    for name in s.catalog["order"]:
        spec = s.catalog["modules"][name]
        paths = enabled({"modules": entries})
        if unmet(spec, paths):
            entries[name] = {"off": inapplicable(spec)}
            continue
        chosen = choice(s, name, spec, sides, paths)
        entries[name] = {"off": off_reason(s, name, spec)} if chosen is None else module_settings(s, name, spec, chosen, entries)
    return entries


def choice(s: Session, name: str, spec: dict, sides: tuple[str, ...], paths: frozenset[str]) -> list[str] | None:
    if name in SIDES and name not in sides:
        return None
    extensions = {extension: meta for extension, meta in spec.get("extensions", {}).items() if not unmet(meta, paths)}
    chosen = []
    for index, group in enumerate(choice_groups(name, spec)):
        members = [extension for extension in group.members if extension in extensions]
        first = index == 0
        values = members + ([NONE if members else ON] if group.bounds.get("min", 0) == 0 else []) \
            + ([OFF] if first and not spec.get("required") and name not in SIDES else [])
        if len(values) == 1:
            picked = values
        else:
            question = choice_question(name, spec, group, first, values, extensions)
            if first and (found := origin_extension(s, extensions, values)):
                question.default = [found] if group.multi else found
                question.why = msg("why_origin", origin_parts(s.root)["url"])
            value = s.ask(question)
            picked = value if isinstance(value, list) else [value]
        if OFF in picked:
            return None
        chosen += [extension for extension in members if extension in picked]
    return chosen


def off_reason(s: Session, name: str, spec: dict) -> str:
    reason = spec.get("off", {}).get("reason", msg("off_module", name))
    key = f"modules.{name}.off"
    if not s.unowned(key):
        return s.value(key, present, reason, decision=True)
    return s.ask(Question(key, "text", msg("q_off_reason", spec["title"]), [], reason, "", reason, parse=present,
                          decision=True))


def module_settings(s: Session, name: str, spec: dict, chosen: list[str], entries: dict) -> dict:
    holders = [(f"modules.{name}.settings", name, spec.get("settings", {}))]
    holders += [(f"modules.{name}.extensions.{extension}", f"{name}/{extension}",
                 spec["extensions"][extension].get("settings", {})) for extension in chosen]
    values: dict[str, dict] = {prefix: {} for prefix, _, _ in holders}
    paths = enabled({"modules": entries})
    for prefix, where, specs in holders:
        for key, meta in specs.items():
            if meta["kind"] != "decision" or unmet(meta, paths):
                continue
            if "default" in meta:
                found = s.ask(decision_question(f"{prefix}.{key}", where, meta, setting_parser(where, key, meta), meta["default"]))
            else:
                found = setting_value(s, f"{prefix}.{key}", where, key, meta, entries)
            if found is not MISSING:
                values[prefix][key] = found
    for prefix, where, specs in holders if not s.decisions else []:
        for key, meta in specs.items():
            if meta["kind"] == "fact":
                found = setting_value(s, f"{prefix}.{key}", where, key, meta, entries)
                if found is not MISSING:
                    values[prefix][key] = found
    ordered = [{key: values[prefix][key] for key in specs if key in values[prefix]} for prefix, _, specs in holders]
    entry = {"settings": ordered[0]} if spec.get("settings") else {}
    entry["extensions"] = dict(zip(chosen, ordered[1:]))
    return entry


def setting_value(s: Session, key: str, where: str, name: str, meta: dict, entries: dict):
    parse = setting_parser(where, name, meta)
    if meta["kind"] == "decision":
        if "in" in meta:
            return s.ask(listed_question(entries, key, where, meta, parse))
        return s.ask(decision_question(key, where, meta, parse))
    value = s.value(key, parse, MISSING, asked=True)
    if value is MISSING:
        question = fact_question(key, where, meta, parse)
        found = origin_parts(s.root)
        if meta.get("origin") in found:
            question.default, question.why = found[meta["origin"]], msg("why_origin", found["url"])
        value = s.ask(question)
    return MISSING if value == "" else value


def app_sides(stack: str, paths: frozenset[str]) -> list[str]:
    if stack in STACKS_WITH_ADAPTER:
        return [side for side in SIDES if f"{side}/{stack}" in paths]
    if stack == "other":
        return [side for side in SIDES if side in paths]
    return ["backend"] * ("backend" in paths)


APP_FACTS = frozenset({"path", "stack", "doc", "skill"})


def entries_parser(roles: tuple[str, ...]):
    def parse(raw) -> dict:
        value = {} if raw in ("", None) else object_parser(raw)
        if not entries_shape(value, roles):
            raise ValueError(msg("answer_entries", ", ".join(roles)))
        return value
    return parse


def app_entries(s: Session, modules: dict) -> list[dict]:
    paths = enabled({"modules": modules})
    known = sorted({key.split(".")[1] for key in s.answers if key.startswith("apps.") and key.count(".") >= 2})
    if not known and not any(side in paths for side in SIDES):
        return []

    def chosen(raw) -> list[str]:
        picked = listed(raw)
        broken = [name for name in picked if not isinstance(name, str) or slug(name).strip("-") != name]
        if broken:
            raise ValueError(msg("answer_app_ids", ", ".join(map(str, broken))))
        return picked

    question = Question("apps", "text", msg("q_apps"), [], known, rule=msg("rule_apps"), parse=chosen)
    apps = []
    for name in s.ask(question):
        where = f"apps.{name}"
        path = s.ask(Question(f"{where}.path", "text", msg("q_app_path", name), [], None, parse=matching(r"[^\s/][^\s]*")))
        stack = s.ask(Question(f"{where}.stack", "text", msg("q_app_stack", name), [], None, rule=", ".join(KNOWN_STACKS),
                               parse=one_of(list(KNOWN_STACKS))))
        sides = app_sides(stack, paths) or list(SIDES)
        side = sides[0] if len(sides) == 1 else s.ask(Question(
            f"{where}.side", "single", msg("q_app_side", name, path),
            [option(item, item) for item in sides], "frontend" if "frontend" in sides else sides[0], parse=one_of(sides)))
        app = {"id": name, "path": path, "side": side, "stack": stack}
        scripts = package_scripts(s.root / path / "package.json") if stack == "node" and s.root else None
        app["check"] = s.ask(Question(f"{where}.check", "text", msg("q_app_check", name), [], None,
                                      "", msg("rule_app_check"), parse=app_check(stack, scripts)))
        roles = app_roles()
        entries = s.ask(Question(f"{where}.entries", "text", msg("q_app_entries", name), [], {},
                                 "", msg("rule_app_entries", ", ".join(roles)), parse=entries_parser(roles)))
        if entries:
            app["entries"] = entries
        configs = s.ask(Question(f"{where}.configs", "text", msg("q_app_configs", name), [], [],
                                 "", msg("rule_app_configs"), parse=docs_list))
        if configs:
            app["configs"] = configs
        if stack not in STACKS_WITH_ADAPTER and "architecture" not in entries:
            app["architectureWaiver"] = s.ask(Question(f"{where}.architectureWaiver", "text", msg("q_app_waiver", name),
                                                       rule=msg("rule_app_waiver"), parse=present))
        if stack == "node":
            waiver = s.ask(Question(f"{where}.architectureWaiver", "text", msg("q_app_layers", name), [], "",
                                    rule=msg("rule_app_layers"), parse=optional_text))
            if waiver:
                app["architectureWaiver"] = waiver
                if entries.get("architecture") == entries.get("lint"):
                    entries.pop("architecture", None)
                    if not entries:
                        app.pop("entries", None)
        for extra in ("doc", "skill"):
            found = s.value(f"{where}.{extra}", optional_text, "")
            if found:
                app[extra] = found
        apps.append(app)
    return apps


def answers_from(project: dict, catalog: dict) -> dict:
    found: dict = {}
    modules = modules_of(project)
    sides = tuple(side for side in SIDES if is_on(modules.get(side)))
    found.update({"shape": name for name, shape in SHAPES.items() if shape == sides})
    found.update({key: lookup(project, key) for key in IDENTITY if lookup(project, key) is not None})
    found.update({f"agents.{key}": project["agents"][key] for key in catalog["agents"]
                  if isinstance(project.get("agents"), dict) and key in project["agents"]})
    docs = project.get("docs") if isinstance(project.get("docs"), dict) else {}
    found.update({f"docs.{key}": docs[key] for key in DOCS_ASKED if key in docs})
    if "docs.vendoredSkills" in found:
        found["docs.vendoredSkills"] = own_skills(found["docs.vendoredSkills"], shipped_skills(catalog))
    if changed := {key: value for key, value in docs.items() if key not in DOCS_ASKED and DOCS.get(key) != value}:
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
    if key in ("shape", "apps", "docs", *OWN_SECTIONS, *SUMMARIES) or key in IDENTITY or key.removeprefix("docs.") in DOCS_ASKED:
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
    if state.get("alone"):
        data["alone"] = state["alone"]
    (root / ANSWERS).parent.mkdir(parents=True, exist_ok=True)
    (root / ANSWERS).write_text(json_text(data), encoding="utf-8", newline="\n")


def packed_decisions() -> dict:
    path = HERE / CONFIG
    return load_json(path, msg("json_broken", path, "-")).get("decisions", {}) if path.is_file() else {}


MODULE_CHOICE = re.compile(r"modules\.[a-z0-9-]+(:[a-z0-9-]+)?")


def removed(item: Question, value):
    if not MODULE_CHOICE.fullmatch(item.id):
        return value
    offered = {option["value"] for option in item.options}
    for empty in (OFF, NONE):
        if empty in offered:
            return [empty] if item.kind == "multi" else empty
    return value


def owner_question(catalog: dict, root: Path, answers: dict, incoming: set, reopened: dict,
                   summaries: dict, alone: set) -> Question | None:
    while True:
        session = Session(catalog, root, answers, incoming, reopened=reopened, decisions=True, batching=True, alone=alone)
        try:
            configured(session)
        except Pending:
            pass
        group = None if session.single else DEFAULTS if session.batch[DEFAULTS] else None
        if group is None:
            return session.single
        question = summary_question(group, session.batch[group])
        if group not in summaries:
            return question
        try:
            revised = question.parse(summaries.pop(group))
        except ValueError as error:
            raise Refusal(msg("configure_bad_answer", group, error)) from None
        for item, value in session.batch[group]:
            if item.id in revised:
                answers.pop(item.id, None)
                reopened[item.id] = removed(item, value)
                alone.add(item.id)
            else:
                listed = item.catalog_value is not None and value == item.catalog_value
                answers[item.id] = {"value": value, "by": "default" if listed else "owner"}


def migrate(answers: dict, reopened: dict, catalog: dict, alone: set) -> None:
    for entry in answers.values():
        if entry.get("by") == "detected":
            entry["by"] = "owner"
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
        alone.add("modules.ci-agent")


def held(root: Path, answers: dict, reopened: dict, catalog: dict) -> None:
    manifest = root / PROJECT
    if not manifest.is_file():
        return
    project = load_json(manifest, msg("json_broken", manifest, "-"))
    for key, value in answers_from(project, catalog).items():
        if key.startswith("apps.") and key not in answers and key not in reopened:
            answers[key] = {"value": value, "by": "owner"}


def reopen_all(answers: dict, reopened: dict) -> None:
    for key in list(answers):
        by = answers[key].get("by")
        if key.startswith("apps.") and key.rsplit(".", 1)[-1] in APP_FACTS:
            continue
        if by == "default":
            del answers[key]
        elif by != PACKED:
            entry = answers.pop(key)
            reopened[key] = entry.get("value", entry.get("raw"))


def settle(root: Path, given: dict | None = None, change: bool = False) -> tuple[Question | None, list[str]]:
    given = dict(given or {})
    catalog = load_catalog()
    state = read_answers(root)
    answers, reopened = state.setdefault("answers", {}), state.setdefault("reopened", {})
    alone = set(state.get("alone", []))
    migrate(answers, reopened, catalog, alone)
    held(root, answers, reopened, catalog)
    for entries in (answers, reopened):
        for key in list(entries):
            try:
                known_id(key, catalog)
            except Refusal:
                del entries[key]
    if manifest_stale(root, state):
        imported(root, state, catalog)
    installed = load_json(root / INSTALLED_CATALOG, "") if (root / INSTALLED_CATALOG).is_file() else {}
    for key, value in CORE_BEFORE_MODULES.items():
        if installed and key.split(".")[1] not in installed.get("modules", {}) and key not in answers and key not in reopened:
            reopened[key] = value
    for key, value in packed_decisions().items():
        if key not in answers and key not in reopened:
            answers[key] = {"value": value, "by": PACKED}
    if change:
        reopen_all(answers, reopened)
        alone.clear()
    summaries = {key: given.pop(key) for key in SUMMARIES if key in given}
    for key, value in given.items():
        known_id(key, catalog)
        answers[key] = {"raw": value, "by": "owner"}
        reopened.pop(key, None)
        alone.discard(key)
    pending = owner_question(catalog, root, answers, set(given), reopened, summaries, alone)
    if summaries:
        raise Refusal(msg("configure_summary_unused", ", ".join(sorted(summaries))))
    session = Session(catalog, root, answers, set(given), reopened=reopened)
    project = None
    if pending is None:
        try:
            project = configured(session)
        except Pending as stop:
            pending = stop.question
    problems = []
    if project is not None:
        target, text = root / PROJECT, json_text(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_text(encoding="utf-8") != text:
            target.write_text(text, encoding="utf-8", newline="\n")
        stamped(state, text.encode("utf-8"), answers_from(project, catalog))
        problems = validate(project, root, catalog)
        for key, value in reopened.items():
            answers.setdefault(key, {"value": value, "by": "owner"})
        reopened.clear()
    state["alone"] = sorted(alone & set(reopened))
    write_answers(root, state)
    return pending, problems
