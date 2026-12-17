from __future__ import annotations

import json
import re

from installer.catalog import enabled, shape_problems
from installer.resources import CATALOG, SOURCES

from .context import msg

CATALOG_FILE = CATALOG
SETTING_SHAPES = ("text", "texts", "number", "records", "choice", "choices", "flag", "object")
CHOICE_SHAPES = ("choice", "choices")
# Поля настройки, которых читатель правила rule_setting не читает: значение - литерал манифеста или default.
RULE_UNREAD = frozenset({"kind", "question", "labels", "requires", "keyRequires", "origin", "sources", "secrets", "required"})
# Форма provider расширения agents: ее читают agent_hook.Agent.provider, agent_provider.KINDS и agent_links.
TEXT, ARGV = {"shape": "text", "required": True}, {"shape": "texts", "required": True}
PROVIDER = {"shape": "object", "properties": {
    "binary": TEXT, "model": TEXT, "efforts": {"shape": "object", "each": TEXT, "required": True},
    "commonPrompts": {**ARGV, "pattern": r"\.harness/kit/[^ ]+\.md"}, "hook": {**TEXT, "pattern": "[a-z][a-z0-9-]*"},
    "skillPrefix": {**TEXT, "pattern": r"[^\sA-Za-z0-9]"}, "journaled": {"shape": "flag", "required": True},
    "transcripts": {"shape": "flag", "required": True},
    "secretOptional": {"shape": "flag", "required": True}, "folder": {**TEXT, "pattern": r"\.[a-z]+"},
    "rules": {"shape": "text", "pattern": r"\.[a-z]+"}, "skills": {"shape": "flag"},
    "instructions": {"shape": "text", "pattern": r"[A-Z]+\.md"},
    "strayCredentials": {**ARGV, "pattern": "[A-Z][A-Z0-9_]*", "minimum": 0}, "denies": {**ARGV, "minimum": 0}}}
NAME_WORDS, QUESTION_WORDS, REASON_WORDS = 5, 12, 14
MODULE_FIELDS = frozenset({"question", "item", "requires", "secretsUse",
                           "select", "default", "required", "off", "settings", "extensions", "gates"})
EXTENSION_FIELDS = frozenset({"title", "requires", "settings", "secretsUse", "secrets", "credentials", "provider", "adapter",
                              "origin", "workflows", "policies", "machineText", "events", "readsIssues", "gates", "question", "off", "plan", "paths", "fragments",
                              "formerly"})
SETTING_FIELDS = frozenset({"shape", "fields", "values", "properties", "each", "kind", "sources", "required", "default",
                            "pattern", "minimum", "question", "labels", "requires", "keyRequires", "secrets", "origin", "names"})
SETTING_NAME_MARKS = (":", ";", "(", ")", " - ")
NAME_MARKS = (*SETTING_NAME_MARKS, ",")
NAME_START = re.compile(r"[a-z.\d]")
PHRASE_CAPITAL = re.compile(r"[А-ЯЁ](?![А-ЯЁ])")
TYPOGRAPHY = re.compile(r"[—–«»…→]|кэш", re.I)


def catalog_paths(modules: dict) -> frozenset[str]:
    """Пути, которые может назвать условие файла: включенные пути проекта со всеми модулями каталога."""
    return enabled(every_module(modules))


def setting_holders(modules: dict):
    """Носители настроек каталога: модуль и каждое его расширение - путь и схемы настроек."""
    for name, spec in {**modules["modules"], "git": modules["git"]}.items():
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
        if "question" in spec or spec.get("required"):
            problems += question_breaks(f"{name}.question", spec.get("question"))
        if "item" in spec:
            problems += text_breaks(f"{name}.item", spec["item"], NAME_WORDS, NAME_MARKS)
        if ("item" in spec) != (name in modules.get("extras", [])):
            problems.append(msg("kit_catalog_extras", name))
        for required in spec.get("requires", []) + [r for ext in extensions.values() for r in ext.get("requires", [])]:
            if not set(required.split("|")) <= paths:
                problems.append(msg("kit_catalog_requires", name, required))
        problems += unknown_fields(name, spec, MODULE_FIELDS)
        for extension, meta in extensions.items():
            problems += unknown_fields(f"{name}/{extension}", meta, EXTENSION_FIELDS)
            problems += text_breaks(f"{name}/{extension}.title", meta.get("title"), NAME_WORDS, NAME_MARKS)
            if "question" in meta:
                problems += question_breaks(f"{name}/{extension}.question", meta["question"])
            if "off" in meta:
                problems += text_breaks(f"{name}/{extension}.off.reason", meta["off"].get("reason"), REASON_WORDS)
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
        default = spec.get("default")
        if default is not None and not set(default if isinstance(default, list) else [default]) <= (set(extensions) or {"on"}):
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
            order, module = modules["order"], where.partition("/")[0]
            for required in setting.get("requires", []):
                owners = [each.partition("/")[0] for each in required.split("|")]
                if not set(required.split("|")) <= paths or "question" in setting and module in order \
                        and any(owner not in order or order.index(owner) >= order.index(module) for owner in owners):
                    problems.append(msg("kit_catalog_setting_requires", place, required))
            owned = setting.get("keyRequires", {})
            default = setting.get("default")
            if owned and (setting.get("shape") != "object" or default and not set(owned) <= set(default)):
                problems.append(msg("kit_catalog_setting", place))
            problems += [msg("kit_catalog_setting_requires", f"{place}.{key}", required) for key, requirements in owned.items()
                         for required in requirements if not set(required.split("|")) <= paths]
    return [f"{CATALOG_FILE}: {line}" for line in problems]


def setting_problems(place: str, setting: dict) -> list[str]:
    """Схема настройки SETTING_FIELDS: общая для настроек каталога и настроек правил методологии."""
    problems = unknown_fields(place, setting, SETTING_FIELDS)
    if setting.get("shape") not in SETTING_SHAPES:
        problems.append(msg("kit_catalog_setting", place))
    values = setting.get("values")
    if (setting.get("shape") in CHOICE_SHAPES) != isinstance(values, list) or values == [] \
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


def every_module(modules: dict) -> dict:
    """Проект со всеми модулями и расширениями каталога."""
    return {"modules": {name: {"extensions": {extension: {} for extension in spec.get("extensions", {})}}
                        for name, spec in modules["modules"].items()},
            "git": {"extensions": {extension: {} for extension in modules["git"]["extensions"]}},
            "apps": [{"stack": stack} for stack in modules["stacks"]]}


