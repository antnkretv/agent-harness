from __future__ import annotations

import ast
import functools
import itertools
import json
import posixpath
import re
from pathlib import Path

from installer.catalog import (
    FILE_FIELDS,
    catalog_setting,
    effective,
    condition_path,
    file_modules,
    lookup,
    missing_path,
    path_pattern,
    EXPLICIT_PLACES,
    setting_condition,
    shape_problems,
    wanted,
)
from installer.documents import block_of, markers, merge_json
from installer.render import AGENT_SERVERS, fragment_folder
from installer.links import installed_links, installed_test
from installer.cli import archive_commands
from installer.verify import purpose_key, shipped_module
from installer.resources import (
    TEMPLATES as INSTALLER_MESSAGES,
    DOCS_TOKEN,
    DOCS_URL_TOKEN,
    KIT_MANIFEST,
    source_of,
    loader,
    PROJECT_BLOCK,
    CONDITION,
    METHODOLOGY,
    PLACEHOLDER,
    SEED_FOLDERS,
    SERVICE_AREAS,
    SETTINGS_DEFAULTS,
    place_of,
)

from .methodology_form import METHODOLOGY as METHODOLOGY_FORM
from .catalog_checks import catalog_paths, catalog_problems, rule_setting_problems, setting_holders, unknown_fields
from .context import KIT, REFERENCE, SHIPPED, catalog, msg
from .source import tree_files


INTERNAL_DOCS = ("docs/maintainers/",)
DOCS_LINK = re.compile(r"(?:" + re.escape(DOCS_TOKEN) + "|" + re.escape(DOCS_URL_TOKEN) + r"|\]\(docs/reference)/([\w-]+(?:/[\w-]+)*(?:\.md|/))(?:#([\w-]+))?")
GIT_READ = (".gitignore", ".gitattributes")


def internal_docs(shipped: list[str]) -> list[str]:
    problems = []
    for path in shipped:
        try:
            text = (KIT / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        problems += [msg("kit_internal_link", path, name) for name in INTERNAL_DOCS if name in text]
        for found in DOCS_LINK.finditer(text):
            target, anchor = KIT / "docs" / "reference" / found.group(1), found.group(2)
            if not target.exists():
                problems.append(msg("kit_docs_target", path, found.group(0)))
            elif anchor and target.is_file() and anchor not in heading_slugs(target):
                problems.append(msg("kit_docs_target", path, found.group(0)))
    return problems


@functools.cache
def heading_slugs(path: Path) -> set[str]:
    headings = re.findall(r"^#{1,6} +(.+?) *$", path.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-") for heading in headings}


def composition(kit: dict) -> list[str]:
    problems = []
    files = tree_files()
    declared = {f"payload/{path}" for path in kit["files"]}
    present = {path for path in files if path.startswith("payload/")}
    problems += [msg("kit_undeclared", path) for path in sorted(present - declared)]
    problems += [msg("kit_missing", path) for path in sorted(declared - present)]
    # Правила и отличия записей читаются из исходного kit.json: load_kit отдает уже развернутую таблицу.
    source = json.loads((KIT / KIT_MANIFEST).read_text(encoding="utf-8"))
    problems += [msg("kit_rule_unused", rule["glob"]) for rule in source["pathRules"]
                 if not any(path_pattern(rule["glob"]).match(path.removeprefix("payload/")) for path in present)]
    fields = set(FILE_FIELDS) - {"executable"}
    for rule in source["pathRules"]:
        problems += unknown_fields(rule["glob"], rule, fields | {"glob"}, "kit_field_unknown")
    for path, meta in source["files"].items():
        problems += unknown_fields(path, meta, fields, "kit_field_unknown")
    problems += [msg("kit_module_missing", path) for path, meta in sorted(kit["files"].items()) if "module" not in meta]
    problems += internal_docs([*files, *SHIPPED])
    modules = catalog()
    problems += catalog_problems(modules)
    kept, flagged = set(loader().OWN_ARCHIVE), archive_commands()
    if kept != flagged:
        problems.append(msg("kit_loader_archive", ", ".join(sorted(kept)), ", ".join(sorted(flagged))))
    methodology = functools.reduce(merge_json, (json.loads(path.read_text(encoding="utf-8")) for path in
                                                [KIT / "payload" / METHODOLOGY, *sorted(KIT.glob("fragments/*/" + METHODOLOGY))]))
    problems += [f"{METHODOLOGY}: {line}" for line in shape_problems(methodology, METHODOLOGY_FORM)]
    problems += [f"{METHODOLOGY}: {line}" for line in rule_setting_problems(methodology)]
    budget = max(entry["budget"] for entry in methodology["review"]["passes"])
    if methodology["review"]["limits"]["stallRounds"] <= budget:
        problems.append(msg("kit_review_stall_low", methodology["review"]["limits"]["stallRounds"], budget))
    registry = json.loads((KIT / "payload/.harness/templates/variables.json").read_text(encoding="utf-8"))["variables"]
    table = (KIT / "docs/reference/templates.md").read_text(encoding="utf-8").partition("## Переменные агента")[2]
    if dict(re.findall(r"^\| `(\w+)` \| (.+) \|$", table, re.M)) != {name: entry["about"] for name, entry in registry.items()}:
        problems.append(msg("kit_template_variables_table"))
    seeds = {path for path, meta in kit["files"].items() if meta.get("role") == "seed"}
    problems += seed_problems(kit)
    problems += [msg("kit_rule_seed_anchor", rule["id"], rule["doc"]) for rule in methodology["rules"]
                 if rule["doc"].partition("#")[0] in seeds and "#" in rule["doc"]]
    paths = catalog_paths(modules)
    for path, meta in kit["files"].items():
        for module in file_modules(meta) + [option for item in meta.get("also", []) for option in item.split("|")]:
            if module not in paths:
                problems.append(msg("kit_module_unknown", path, module))
        if meta.get("role") not in ("managed", "seed", "block", "json"):
            problems.append(msg("kit_role_unknown", path, meta.get("role")))
        if "place" in meta and (meta.get("role", "managed") != "managed" or meta["place"] not in EXPLICIT_PLACES):
            problems.append(msg("kit_place_unknown", path, meta["place"]))
        if posixpath.basename(path) in GIT_READ and place_of(meta.get("role", "managed"), meta.get("place", "")) != "shell":
            problems.append(msg("kit_git_read_place", path))
    for record in shipped_module("lib/manifest.py").kit_gates(methodology, modules).values():
        record = {"module": "core", **record}
        meta = kit["files"].get(source_of(record.get("gate") or ""))
        if record["module"] not in paths:
            problems.append(msg("kit_rule_module_unknown", record["id"], record["module"]))
        elif meta is not None and record["module"] not in file_modules(meta):
            problems.append(msg("kit_rule_module_file", record["id"], record["module"], record["gate"],
                                ", ".join(file_modules(meta))))
    folders = {fragment_folder(path) for path in paths}
    for path in files:
        if path.startswith("fragments/"):
            folder, target = path.split("/", 2)[1:]
            if folder not in folders or target not in kit["files"]:
                problems.append(msg("kit_fragment_orphan", path))
    for name in SHIPPED:
        if not (KIT / name).is_file():
            problems.append(msg("kit_missing", name))
    for path, meta in kit["files"].items():
        source = KIT / "payload" / path
        if not source.is_file():
            continue
        text = source.read_text(encoding="utf-8", errors="replace").replace(DOCS_TOKEN, "").replace(DOCS_URL_TOKEN, "")
        templated = bool(PLACEHOLDER.search(text) or CONDITION.search(text))
        if templated != bool(meta.get("render")):
            problems.append(msg("kit_render_flag", path, templated))
        if templated:
            problems += condition_problems(path, text, paths)
        if meta.get("role") == "block":
            if path.endswith(".md"):
                problems.append(msg("kit_block_markdown", path))
            kinds = (PROJECT_BLOCK,) if path in AGENT_SERVERS else (meta.get("app", "core"), PROJECT_BLOCK)
            for begin, end in (markers(path, kind) for kind in kinds):
                if block_of(text, begin, end) is None:
                    problems.append(msg("kit_block_markers", path, begin))
    problems += project_link_problems(kit)
    problems += notification_problems(kit, modules)
    problems += workflow_role_problems(modules)
    problems += event_reader_problems(modules, methodology)
    problems += adapter_problems(kit, modules)
    problems += agent_name_problems(kit, modules)
    problems += wiring_problems(kit, files, paths)
    problems += reference_problems(kit, modules)
    problems += rule_reference_problems(methodology)
    problems += listing_problems(kit)
    problems += settings_problems()
    tree = ast.parse((KIT / "payload/.harness/scripts/areas.py").read_text(encoding="utf-8"))
    service = sorted(next([ast.literal_eval(key) for key in node.value.keys] for node in tree.body
                          if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "SERVICE"))
    if service != sorted(SERVICE_AREAS):
        problems.append(msg("kit_service_areas", ", ".join(service), ", ".join(SERVICE_AREAS)))
    named = {purpose_key(item["name"]): item["name"] for item in kit.get("dependencies", [])}
    problems += [msg("kit_dep_purpose", name, key) for key, name in named.items() if key not in INSTALLER_MESSAGES]
    problems += [msg("kit_dep_purpose_stale", key) for key in INSTALLER_MESSAGES if key.startswith("dep_") and key not in named]
    for item in kit.get("dependencies", []):
        if item.get("pinSetting"):
            pinned = lookup(effective({"modules": {name: {"extensions": {extension: {} for extension in spec.get("extensions", {})}}
                                                   for name, spec in modules["modules"].items()}}), item["pinSetting"])
            if pinned != item.get("pinned"):
                problems.append(msg("kit_pin_drift", item["name"], item.get("pinned"), item["pinSetting"], pinned or "-"))
        if item.get("pinFile"):
            pinned = re.search(item["pinPattern"], (KIT / "payload" / item["pinFile"]).read_text(encoding="utf-8"))
            if not pinned or pinned.group(1) != item.get("pinned"):
                problems.append(msg("kit_pin_drift", item["name"], item.get("pinned"), item["pinFile"],
                                    pinned.group(1) if pinned else "-"))
    return problems


MODULE_PATH = r"[a-z][a-z0-9-]*(?:/[a-z][a-z0-9-]*)?"


NOTIFICATIONS = "notifications"
CHANNELS = ".harness/notify/channels/"
SECRET_SLOT = re.compile(r"secrets\[steps\.[\w-]+\.outputs\.secret-(\d+)\]")
WIRED = re.compile(r"((?:\.claude|\.codex|\.cursor|\.harness)/[\w./-]+\.(?:py|sh|ps1))")
AGENT_DIRS = (".claude/", ".cursor/", ".codex/")


def strings(node):
    """Строки JSON на любой глубине: команду хука каждый агент кладет в свое поле."""
    if isinstance(node, str):
        yield node
    for value in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from strings(value)


def condition_paths(*paths: str) -> frozenset[str]:
    """Включенные пути наименьшей установки, где условие держится: путь и его модуль."""
    return frozenset({"core", *paths, *(path.partition("/")[0] for path in paths)})


def condition_problems(where: str, text: str, paths: frozenset[str]) -> list[str]:
    """Условие шаблона называет путь каталога, а setting: - настройку выбора и одно из ее значений: опечатка
    молча сняла бы участок из каждой установки."""
    problems = []
    for _, condition, _ in CONDITION.findall(text):
        kind, _, value = condition.partition(":")
        if kind != "setting" and "|" in value:
            problems += [msg("kit_module_unknown", where, f"{kind}:{item}") for item in value.split("|")
                         if condition_path(kind, item) not in paths]
            continue
        path = condition_path(kind, value)
        if kind == "setting":
            path, key, expected = setting_condition(value)
            if expected not in catalog_setting(path, key).get("values", {}):
                problems.append(msg("kit_condition_setting", where, condition))
        elif path is not None and path not in paths:
            problems.append(msg("kit_module_unknown", where, condition))
    return problems


def wiring_problems(kit: dict, tree: list[str], paths: frozenset[str]) -> list[str]:
    """Конфиг агента и его фрагмент вызывают только скрипты, которые ставятся при том же условии: хук без файла
    падает на каждом старте сессии или вызове."""
    files, problems = kit["files"], []
    folders = {fragment_folder(path): path for path in paths}
    hosts = [(f"payload/{path}", path, ()) for path in files if path.startswith(AGENT_DIRS) and path.endswith(".json")]
    for path in tree:
        _, folder, target = (path.split("/", 2) + ["", ""])[:3]
        if path.startswith("fragments/") and target.startswith(AGENT_DIRS) and target.endswith(".json") and folder in folders:
            hosts.append((path, target, (folders[folder],)))
    for source, host, extra in hosts:
        meta = files.get(host)
        if meta is None:
            continue
        text = "\n".join(strings(json.loads((KIT / source).read_text(encoding="utf-8")))).replace("\\", "/")
        wired = sorted(set(WIRED.findall(text)) & set(files))
        variants = itertools.product(*(item.split("|") for item in meta.get("also", [])))
        for module, also in itertools.product(file_modules(meta), variants):
            enabled = condition_paths(module, *extra, *also)
            for script in wired:
                if (needed := missing_path(files[script], enabled)) is not None:
                    problems.append(msg("kit_wiring_absent", source, module, script, needed))
    return problems


def adapter_problems(kit: dict, modules: dict) -> list[str]:
    """Поле adapter расширения называет класс в .harness/lib комплекта, который ставится с этим расширением. У
    модуля с адаптерами его объявляет каждое расширение: иначе выбранная технология молча дала бы пустой интерфейс."""
    problems = []
    for name, spec in modules["modules"].items():
        extensions = spec.get("extensions", {})
        declared = {extension: meta["adapter"] for extension, meta in extensions.items() if "adapter" in meta}
        if declared and set(declared) != set(extensions):
            problems.append(msg("kit_adapter_missing", name, ", ".join(sorted(set(extensions) - set(declared)))))
        for extension, named in sorted(declared.items()):
            source, _, cls = named.rpartition(".")
            path = f".harness/lib/{source}.py"
            meta = kit["files"].get(path)
            shipped = meta is not None and wanted(meta, condition_paths(f"{name}/{extension}"))
            text = (KIT / "payload" / path).read_text(encoding="utf-8") if shipped else ""
            if not re.search(rf"^class {re.escape(cls)}\b", text, re.M):
                problems.append(msg("kit_adapter_broken", f"{name}/{extension}", named, path))
    return problems


def agent_name_problems(kit: dict, modules: dict) -> list[str]:
    agents = modules["modules"]["agents"]["extensions"]
    named = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted({*agents, *(spec["provider"]["hook"] for spec in agents.values())}))) + r")\b", re.I)
    problems = []
    for path, meta in sorted(kit["files"].items()):
        source = KIT / "payload" / path
        if file_modules(meta) == ["core"] and path.endswith((".py", ".sh", "messages.env")) and source.is_file():
            if found := named.search(source.read_text(encoding="utf-8")):
                problems.append(msg("kit_core_agent_name", path, found.group(0)))
    return problems


def workflow_role_problems(modules: dict) -> list[str]:
    """Каждый поставщик кода называет workflows всех ролей, которые называет шаг методологии. Роль сверх них - роль
    адаптера поставщика: его файл читает ее вызовом workflow("<роль>")."""
    roles = sorted(METHODOLOGY_FORM["properties"]["processes"]["each"]["properties"]["steps"]["properties"]["workflow"]["values"])
    problems = []
    for name, spec in sorted(modules["git"]["extensions"].items()):
        named = spec.get("workflows", {})
        if not set(roles) <= set(named):
            problems.append(msg("kit_workflow_roles", f"forge/{name}", ", ".join(sorted(named)), ", ".join(roles)))
        adapter = KIT / "payload" / ".harness" / "lib" / (spec.get("adapter", "").split(".")[0] + ".py")
        text = adapter.read_text(encoding="utf-8") if adapter.is_file() else ""
        problems += [msg("kit_workflow_adapter_role", f"forge/{name}", role, adapter.name, role)
                     for role in sorted(set(named) - set(roles)) if f'workflow("{role}")' not in text]
    return problems


def event_reader_problems(modules: dict, methodology: dict) -> list[str]:
    """Читатели событий поставщика кода (поле events каталога) - модуль ревью методологии и модули входов kind agent:
    по ним forge-setup.py заводит вебхук событий, а agent-event.py запускает модули."""
    launched = {methodology["review"]["module"], *(entry["module"] for entry in methodology["entries"].values()
                                                   if entry["kind"] == "agent")}
    declared = {path for path, spec in shipped_module("lib/manifest_defaults.py").catalog_specs(modules).items() if spec.get("events") is True}
    return [msg("kit_event_readers", ", ".join(sorted(declared)), ", ".join(sorted(launched)))] if declared != launched else []


def notification_problems(kit: dict, modules: dict) -> list[str]:
    """Канал уведомлений - расширение модуля notifications: у каждого расширения каталога есть адаптер
    channels/<имя>.py и политика onFailure, файлы каталога каналов принадлежат своему расширению, а релиз передает
    рассылке столько секретов, сколько могут назвать каналы каталога."""
    problems = []
    channels = modules["modules"].get(NOTIFICATIONS, {}).get("extensions", {})
    for name, meta in sorted(channels.items()):
        adapter = kit["files"].get(f"{CHANNELS}{name}.py", {})
        if adapter.get("module") != f"{NOTIFICATIONS}/{name}":
            problems.append(msg("kit_notify_adapter", name, f"{CHANNELS}{name}.py"))
        if "onFailure" not in meta.get("settings", {}):
            problems.append(msg("kit_notify_policy", name))
    for path, meta in sorted(kit["files"].items()):
        channel = path[len(CHANNELS):].split(".", 1)[0] if path.startswith(CHANNELS) else ""
        if channel and meta.get("module") != f"{NOTIFICATIONS}/{channel}":
            problems.append(msg("kit_notify_foreign", path))
    needed = sum("secret" in setting.get("sources", []) for meta in channels.values()
                 for setting in meta.get("settings", {}).values())
    release = modules["git"]["extensions"]["github"]["workflows"]["release"]
    slots = len(set(SECRET_SLOT.findall((KIT / "payload" / release).read_text(encoding="utf-8"))))
    if needed > slots:
        problems.append(msg("kit_notify_slots", release, slots, needed))
    return problems


REFERENCE_MODULE = re.compile(r"^### `([a-z][a-z0-9-]*)`$")
REFERENCE_ROW = re.compile(rf"^\| `({MODULE_PATH}(?:\.[a-zA-Z]+)?)` \|(.*)\|$")


def catalog_items(modules: dict) -> dict[str, tuple[str, str] | None]:
    """Модули, расширения и настройки каталога; у настройки - вид и форма."""
    items: dict[str, tuple[str, str] | None] = {}
    for path, settings in setting_holders(modules):
        items[path] = None
        items |= {f"{path}.{key}": (setting["kind"], setting["shape"]) for key, setting in settings.items()}
    return items


def item_module(item: str) -> str:
    return item.split(".")[0].split("/")[0]


def project_link_problems(kit: dict) -> list[str]:
    placed = {path for path, meta in kit["files"].items() if place_of(meta.get("role", "managed"), meta.get("place", "")) == "lock"}
    installed = installed_test(set(kit["files"]) - placed, placed)
    problems = []
    for path in sorted(set(kit["files"]) - placed):
        if path.endswith(".md"):
            text = (KIT / "payload" / path).read_text(encoding="utf-8")
            problems += [msg("kit_project_link", path, number, target) for number, target in installed_links(path, text, installed)]
    return problems


def reference_problems(kit: dict, modules: dict) -> list[str]:
    """Справочник параметров называет каждый модуль, расширение и настройку каталога в разделе своего модуля, у
    настройки - вид и форму каталога."""
    expected = catalog_items(modules)
    documented: dict[str, tuple[str, tuple[str, ...]]] = {}
    problems, section = [], None
    for line in (KIT / REFERENCE).read_text(encoding="utf-8").splitlines():
        if line.startswith(("## ", "### ")):
            heading = REFERENCE_MODULE.match(line)
            section = heading.group(1) if heading else None
            item, cells = section, ()
        elif section and (row := REFERENCE_ROW.match(line)) and ("/" in row.group(1) or "." in row.group(1)):
            item, cells = row.group(1), tuple(cell.strip().strip("`") for cell in row.group(2).split("|")[:2])
        else:
            continue
        if item in documented:
            problems.append(msg("kit_reference_twice", item))
        if item:
            documented[item] = (section, cells)
    for item, (place, cells) in sorted(documented.items()):
        if item not in expected:
            problems.append(msg("kit_reference_stale", item))
        elif place != item_module(item):
            problems.append(msg("kit_reference_place", item, place, item_module(item)))
        elif expected[item] and cells != expected[item]:
            problems.append(msg("kit_reference_kind", item, " ".join(cells), " ".join(expected[item])))
    problems += [msg("kit_reference_missing", item, item_module(item)) for item in sorted(set(expected) - set(documented))]
    return problems


RULE_HEADING = re.compile(r"^#### `([a-z][a-z0-9-]*)`$")
RULE_ROW = re.compile(r"^\| `([a-z][A-Za-z]*)` \| `([a-z]+)` \|")


def rule_reference_problems(methodology: dict) -> list[str]:
    """Раздел "Настройки правил" справочника называет каждую настройку правила методологии под заголовком правила
    с формой методологии, и ничего сверх них."""
    expected = {f"{rule['id']}.{key}": setting["shape"] for rule in methodology["rules"]
                for key, setting in (rule.get("settings") or {}).items()}
    text = (KIT / REFERENCE).read_text(encoding="utf-8")
    section = text.split(msg("kit_rule_settings_section") + "\n", 1)[-1].split("\n## ", 1)[0]
    documented, rule, problems = {}, None, []
    for line in section.splitlines():
        if line.startswith("### "):
            rule = None
        elif heading := RULE_HEADING.match(line):
            rule = heading.group(1)
        elif rule and (row := RULE_ROW.match(line)):
            item = f"{rule}.{row.group(1)}"
            if item in documented:
                problems.append(msg("kit_reference_twice", f"rules.{item}"))
            documented[item] = row.group(2)
    problems += [msg("kit_rule_reference_stale", item) for item in sorted(set(documented) - set(expected))]
    problems += [msg("kit_rule_reference_missing", item) for item in sorted(set(expected) - set(documented))]
    return problems + [msg("kit_rule_reference_shape", item, documented[item], shape) for item, shape in sorted(expected.items())
                       if item in documented and documented[item] != shape]


SETTING_LINE = re.compile(r"^(?:\{\{#if module:([\w/-]+)\}\})?([A-Z][A-Z0-9_]*)=", re.M)
SETTING_ROW = re.compile(r"^\| `([A-Z][A-Z0-9_]*)` \| `?([^`|]+?)`? \|", re.M)


def settings_problems() -> list[str]:
    shipped = {name: module or msg("kit_settings_core") for module, name in SETTING_LINE.findall(
        (KIT / "payload" / SETTINGS_DEFAULTS).read_text(encoding="utf-8").replace("{{/if}}", ""))}
    text = (KIT / REFERENCE).read_text(encoding="utf-8")
    section = text.split(msg("kit_settings_section"), 1)[-1].split("\n## ", 1)[0]
    documented = dict(SETTING_ROW.findall(section))
    if documented == shipped:
        return []
    return [msg("kit_settings_table", SETTINGS_DEFAULTS, ", ".join(f"{name} ({module})" for name, module in shipped.items()))]


SEED_CONDITION = re.compile(r"\{\{#(?:if|unless) ")


def seed_problems(kit: dict) -> list[str]:
    """Заготовку установка пишет один раз, change ее не пересобирает. Условный по модулю участок или ссылка на файл
    модуля в ней разошлись бы с деревом после включения или выключения модуля: такое место живет в управляемом
    файле, который пересобирает каждая установка."""
    def modular(target: str) -> bool:
        return target in kit["files"] and "core" not in file_modules(kit["files"][target])

    problems = []
    for path, meta in sorted(kit["files"].items()):
        if meta.get("role") != "seed" or not path.endswith(".md"):
            continue
        text = (KIT / "payload" / path).read_text(encoding="utf-8")
        if SEED_CONDITION.search(text):
            problems.append(msg("kit_seed_condition", path))
        problems += [msg("kit_seed_module_link", path, target, ", ".join(file_modules(kit["files"][target])))
                     for _, target in installed_links(path, text, modular)]
    return problems


SEED_ROW = re.compile(r"^\| \[[^\]]+\]\(\.\./\.\./payload/([^)]+)\) \| `([^`]+)` \|$")


def listing_problems(kit: dict) -> list[str]:
    """Таблица заготовок справочника - вывод из kit.json: строки - ровно заготовки папок SEED_FOLDERS с их модулем,
    правка состава без нее разошлась бы с таблицей молча, поэтому сверка называет строку, которую ждет."""
    expected = {path: ", ".join(file_modules(meta)) for path, meta in kit["files"].items()
                if meta.get("role") == "seed" and path.startswith(SEED_FOLDERS)}
    problems, seeds = [], {}
    for line in (KIT / REFERENCE).read_text(encoding="utf-8").splitlines():
        if row := SEED_ROW.match(line):
            seeds.setdefault(row.group(1), []).append(row.group(2))
    for path in sorted(set(expected) | set(seeds)):
        if seeds.get(path, []) != ([expected[path]] if path in expected else []):
            problems.append(msg("kit_readme_seed", path, expected.get(path, "-")))
    return problems
