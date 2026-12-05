from __future__ import annotations

import functools
import json
import re

from installer.catalog import FILE_FIELDS, enabled, manifest_defaults, shape_problems
from installer.resources import SOURCES

from .context import KIT, msg

CATALOG_FILE = "modules.json"
# Поля настройки, которых читатель правила rule_setting не читает: значение - литерал манифеста или default.
RULE_UNREAD = frozenset({"kind", "question", "labels", "requires", "origin", "sources", "secrets", "required"})
# Форма provider расширения agents: ее читают agent_provider.KINDS, хуки и pipeline_next.
TEXT, ARGV = {"shape": "text", "required": True}, {"shape": "texts", "required": True}
PROVIDER = {"shape": "object", "properties": {
    "binary": TEXT, "model": TEXT, "efforts": {"shape": "object", "each": TEXT, "required": True},
    "commonPrompt": {**TEXT, "pattern": r"\.harness/kit/[^ ]+\.md"}, "hook": {**TEXT, "pattern": "[a-z][a-z0-9-]*"},
    "skillPrefix": {**TEXT, "pattern": r"[^\sA-Za-z0-9]"}, "journaled": {"shape": "flag", "required": True},
    "secretOptional": {"shape": "flag", "required": True},
    "strayCredentials": {**ARGV, "pattern": "[A-Z][A-Z0-9_]*", "minimum": 0}, "denies": {**ARGV, "minimum": 0},
    "delegate": {"shape": "object", "required": True, "properties": {
        "create": {"shape": "texts"}, "start": ARGV, "resume": ARGV, "mode": {"shape": "text", "pattern": "--[a-z-]+"},
        "learn": {"shape": "text"}}}}}
NAME_WORDS, SETTING_NAME_WORDS, QUESTION_WORDS, REASON_WORDS, REPLACEMENT_WORDS = 5, 8, 12, 14, 30
STANDARD_ROWS = {
    "`modules.<м>.title`": NAME_WORDS, "`modules.<м>.question`": QUESTION_WORDS, "`off.reason`": REASON_WORDS,
    "`off.replacement`": REPLACEMENT_WORDS, "`extensions.<р>.title`": NAME_WORDS, "`settings.<н>.title`": SETTING_NAME_WORDS,
}
MODULE_FIELDS = frozenset({"title", "question", "item", "requires", "events", "forgeSecrets", "agent", "secretsUse",
                           "select", "default", "required", "off", "settings", "extensions"})
EXTENSION_FIELDS = frozenset({"title", "requires", "settings", "secretsUse", "secrets", "credentials", "provider", "adapter",
                              "changeTemplate", "issueTemplate", "origin", "workflows", "policies"})
SETTING_FIELDS = frozenset({"shape", "fields", "values", "properties", "each", "kind", "sources", "required", "default",
                            "pattern", "minimum", "title", "question", "labels", "requires", "secrets", "origin"})
CATALOG_SCHEMA = "docs/maintainers/harness.md"
# Таблица документа называет поля записи: поле - имя в первом столбце строки до "." или "<".
SCHEMA_TABLES = {
    "module": (CATALOG_SCHEMA, "Поля модуля `modules.<модуль>`:", MODULE_FIELDS),
    "extension": (CATALOG_SCHEMA, "Поля `extensions.<расширение>`:", EXTENSION_FIELDS),
    "setting": (CATALOG_SCHEMA, "Схема настройки:", SETTING_FIELDS),
    "file": ("MAINTAINING.md", "Поля записи `files`:", frozenset(FILE_FIELDS)),
}
SETTING_NAME_MARKS = (":", ";", "(", ")", " - ")
NAME_MARKS = (*SETTING_NAME_MARKS, ",")
NAME_START = re.compile(r"[a-z.\d]")
PHRASE_CAPITAL = re.compile(r"[А-ЯЁ](?![А-ЯЁ])")
OFF_ADVICE = re.compile(r"\bconfigure\b|\bah (?:init|change)\b|ah\.py|<комплект>|install\.py|--reopen|включите|подключите", re.I)
TYPOGRAPHY = re.compile(r"[—–«»…→]|кэш", re.I)


def catalog_paths(modules: dict) -> frozenset[str]:
    """Пути, которые может назвать условие файла: включенные пути проекта со всеми модулями каталога."""
    return enabled(every_module(modules))


def setting_holders(modules: dict):
    """Носители настроек каталога: модуль и каждое его расширение - путь и схемы настроек."""
    for name, spec in modules["modules"].items():
        settings = spec.get("settings", {})
        yield name, settings
        for extension, meta in spec.get("extensions", {}).items():
            yield f"{name}/{extension}", meta.get("settings", {})


def catalog_problems(modules: dict) -> list[str]:
    """Каталог сам себе не противоречит: порядок вопросов называет каждый модуль, зависимости существуют, полей вне схемы нет."""
    problems = []
    names = modules["modules"]
    if sorted(modules["order"]) != sorted(names) or len(set(modules["order"])) != len(modules["order"]):
        problems.append(msg("kit_catalog_order"))
    paths = catalog_paths(modules)
    for name, spec in names.items():
        extensions = spec.get("extensions", {})
        problems += text_breaks(f"{name}.title", spec.get("title"), NAME_WORDS, NAME_MARKS)
        if "question" in spec or spec.get("required"):
            problems += question_breaks(f"{name}.question", spec.get("question"))
        if "item" in spec:
            problems += text_breaks(f"{name}.item", spec["item"], NAME_WORDS, NAME_MARKS)
        if ("item" in spec) != (name in modules.get("extras", [])):
            problems.append(msg("kit_catalog_extras", name))
        for required in spec.get("requires", []) + [r for ext in extensions.values() for r in ext.get("requires", [])]:
            if required not in paths:
                problems.append(msg("kit_catalog_requires", name, required))
        problems += unknown_fields(name, spec, MODULE_FIELDS)
        for extension, meta in extensions.items():
            problems += unknown_fields(f"{name}/{extension}", meta, EXTENSION_FIELDS)
            problems += text_breaks(f"{name}/{extension}.title", meta.get("title"), NAME_WORDS, NAME_MARKS)
            if "origin" in meta and (not isinstance(meta["origin"], str) or not re.fullmatch(r"[a-z0-9.-]+", meta["origin"])):
                problems.append(msg("kit_catalog_origin_host", f"{name}/{extension}"))
            if name == "agents" or "provider" in meta:
                problems += [line for line in shape_problems(meta.get("provider"), PROVIDER,
                                                                                 f"{name}/{extension}.provider")]
        if spec.get("required") and "off" in spec:
            problems.append(msg("kit_catalog_required_off", name))
        if not spec.get("required"):
            off = spec.get("off", {})
            problems += text_breaks(f"{name}.off.reason", off.get("reason"), REASON_WORDS)
            problems += text_breaks(f"{name}.off.replacement", off.get("replacement"), REPLACEMENT_WORDS)
            if OFF_ADVICE.search(str(off.get("replacement", ""))):
                problems.append(broken(f"{name}.off.replacement", off["replacement"], msg("kit_text_advice")))
        default = spec.get("default")
        if default is not None and not set(default if isinstance(default, list) else [default]) <= set(extensions):
            problems.append(msg("kit_catalog_module_default", name))
    for where, settings in setting_holders(modules):
        for key, setting in settings.items():
            place = f"{where}.{key}"
            problems += setting_problems(place, setting)
            if setting.get("kind") not in ("decision", "fact"):
                problems.append(msg("kit_catalog_setting", place))
            if "origin" in setting and (setting["origin"] not in ("path", "server") or setting.get("kind") != "fact"
                                        or setting.get("shape") != "text"):
                problems.append(msg("kit_catalog_origin", place))
            order = modules["order"]
            for required in setting.get("requires", []):
                owner, module = required.partition("/")[0], where.partition("/")[0]
                if required not in paths or owner not in order or order.index(owner) >= order.index(module):
                    problems.append(msg("kit_catalog_setting_requires", place, required))
    return [f"{CATALOG_FILE}: {line}" for line in problems] + standard_problems() + schema_problems()


def setting_problems(place: str, setting: dict) -> list[str]:
    """Схема настройки SETTING_FIELDS: общая для настроек каталога и настроек правил методологии."""
    problems = unknown_fields(place, setting, SETTING_FIELDS)
    problems += text_breaks(f"{place}.title", setting.get("title"), SETTING_NAME_WORDS, SETTING_NAME_MARKS)
    if setting.get("shape") not in manifest_defaults().SETTING_SHAPES:
        problems.append(msg("kit_catalog_setting", place))
    values = setting.get("values")
    if (setting.get("shape") in manifest_defaults().CHOICE_SHAPES) != isinstance(values, list) or values == [] \
            or isinstance(values, list) and not all(isinstance(value, str) for value in values):
        problems.append(msg("kit_catalog_values", place))
    if not set(setting.get("sources", ["literal"])) <= set(SOURCES):
        problems.append(msg("kit_catalog_setting", place))
    if "question" in setting:
        problems += question_breaks(f"{place}.question", setting["question"])
    if not set(setting.get("labels", {})) <= set(values or []):
        problems.append(msg("kit_catalog_values", place))
    if "default" in setting and shape_problems(setting["default"], setting):
        problems.append(msg("kit_catalog_default", place))
    chosen = setting.get("secrets")
    if chosen is not None and (setting.get("shape") != "choice" or not isinstance(chosen, dict)
                               or not set(chosen) <= set(values or [])):
        problems.append(msg("kit_catalog_setting", place))
    return problems


def rule_setting_problems(methodology: dict) -> list[str]:
    """Настройка правила методологии - та же схема настройки, но без вида и вопроса: ее задает только правка
    манифеста, а читатель rule_setting берет значение по умолчанию, поэтому оно обязательно."""
    problems = []
    for rule in methodology["rules"]:
        for key, setting in (rule.get("settings") or {}).items():
            place = f"rules.{rule['id']}.settings.{key}"
            problems += setting_problems(place, setting)
            if "default" not in setting or RULE_UNREAD & set(setting):
                problems.append(msg("kit_rule_setting", place, ", ".join(sorted(RULE_UNREAD))))
    return problems


def text_breaks(place: str, text, limit: int, marks: tuple[str, ...] | None = None) -> list[str]:
    """Нарушенные границы стандарта текстов: имя - текст со знаками marks, которых в нем нет, фраза - без marks."""
    if not isinstance(text, str) or not text.strip():
        return [broken(place, text, msg("kit_text_empty"))]
    bounds = [msg("kit_text_words", len(text.split()), limit)] if len(text.split()) > limit else []
    bounds += [msg("kit_text_dot")] if text.rstrip().endswith(".") else []
    if marks is None:
        bounds += [msg("kit_text_lower")] if PHRASE_CAPITAL.match(text) else []
    else:
        used = [f'"{mark}"' for mark in marks if mark in text]
        bounds += [msg("kit_text_marks", " ".join(used))] if used else []
        bounds += [] if text[0].isupper() or NAME_START.match(text) else [msg("kit_text_capital")]
    return [broken(place, text, bound) for bound in bounds + typography(text)]


def question_breaks(place: str, text) -> list[str]:
    if not isinstance(text, str) or not text.endswith("?") or text.count("?") != 1 or len(text.split()) > QUESTION_WORDS \
            or not text[0].isupper():
        return [broken(place, text, msg("kit_text_question", QUESTION_WORDS))]
    return [broken(place, text, bound) for bound in typography(text)]


def unknown_fields(place: str, meta: dict, known: set[str], key: str = "kit_catalog_field") -> list[str]:
    """Поле вне схемы записи никто не читает: опечатка или мертвое поле молча ничего не задают."""
    return [msg(key, place, field) for field in sorted(set(meta) - known)]


def typography(text: str) -> list[str]:
    used = sorted(set(TYPOGRAPHY.findall(text)))
    return [msg("kit_text_typography", " ".join(used))] if used else []


def broken(place: str, text, bound: str) -> str:
    return msg("kit_text", place, bound, json.dumps(text, ensure_ascii=False))


def standard_problems() -> list[str]:
    """Таблица стандарта текстов MAINTAINING.md называет те же числа слов, что границы проверки: по ней пишут каталог."""
    rows = {line.split("|")[1].split(",")[0].strip(): line
            for line in (KIT / "MAINTAINING.md").read_text(encoding="utf-8").splitlines() if line.startswith("| `")}
    return [msg("kit_text_standard", field, msg("kit_text_limit", limit)) for field, limit in STANDARD_ROWS.items()
            if msg("kit_text_limit", limit) not in rows.get(field, "")]


@functools.cache
def schema_fields(kind: str) -> frozenset[str]:
    document, caption, _fields = SCHEMA_TABLES[kind]
    lines = (KIT / document).read_text(encoding="utf-8").splitlines()
    if caption not in lines:
        return frozenset()
    rows = []
    for line in lines[lines.index(caption) + 1:]:
        if line.startswith("|"):
            rows.append(line)
        elif rows:
            break
    return frozenset(re.split(r"[.<]", field)[0] for row in rows[2:] for field in re.findall(r"`([^`]+)`", row.split("|")[1]))


def schema_problems() -> list[str]:
    """Поля записи задает код, таблица документа сопровождающего называет те же поля."""
    problems = []
    for kind, (document, caption, fields) in SCHEMA_TABLES.items():
        documented = schema_fields(kind)
        if not documented:
            problems.append(msg("kit_schema_table", document, caption))
        elif documented != fields:
            problems.append(msg("kit_schema_fields", document, caption, ", ".join(sorted(documented)), ", ".join(sorted(fields))))
    return problems


def every_module(modules: dict) -> dict:
    """Проект со всеми модулями и расширениями каталога."""
    return {"modules": {name: {"extensions": {extension: {} for extension in spec.get("extensions", {})}}
                        for name, spec in modules["modules"].items()},
            "apps": [{"stack": stack} for stack in modules["stacks"]]}


