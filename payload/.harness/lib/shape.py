from __future__ import annotations

import json
import os
import re

from platform_messages import msg

SCHEMAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schemas")

TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}

TEXTS = {
    "any": lambda where: msg("shape_any", where),
    "type": lambda where, expected: msg("shape_type", where, expected),
    "const": lambda where, value: msg("shape_const", where, value),
    "enum": lambda where, values: msg("shape_enum", where, values),
    "empty": lambda where: msg("shape_empty", where),
    "pattern": lambda where, pattern: msg("shape_pattern", where, pattern),
    "minimum": lambda where, least: msg("shape_minimum", where, least),
    "min_items": lambda where, least: msg("shape_min_items", where, least),
    "duplicate": lambda where, key: msg("shape_duplicate", where, key),
    "missing": lambda where: msg("shape_missing", where),
    "name": lambda where, pattern: msg("shape_name", where, pattern),
    "unknown": lambda where: msg("shape_unknown", where),
}


def _typed(value, name: str) -> bool:
    if name in ("integer", "number"):
        return not isinstance(value, bool) and isinstance(value, int if name == "integer" else (int, float))
    return isinstance(value, TYPES[name])


def _resolve(schema: dict, root: dict) -> dict:
    while "$ref" in schema:
        schema = root["$defs"][schema["$ref"].rsplit("/", 1)[-1]]
    return schema


def problems(value, schema: dict, where: str = "", root: dict | None = None) -> list[tuple[str, str, tuple]]:
    root = schema if root is None else root
    schema = _resolve(schema, root)
    if "anyOf" in schema:
        if any(not problems(value, option, where, root) for option in schema["anyOf"]):
            return []
        return [(where, "any", ())]
    if "if" in schema:
        branch = schema.get("else" if problems(value, schema["if"], where, root) else "then")
        if branch is not None:
            found = problems(value, branch, where, root)
            if found:
                return found
    expected = schema.get("type")
    if expected and not any(_typed(value, name) for name in ([expected] if isinstance(expected, str) else expected)):
        return [(where, "type", (expected if isinstance(expected, str) else "|".join(expected),))]
    found: list[tuple[str, str, tuple]] = []
    if "const" in schema and value != schema["const"]:
        found.append((where, "const", (schema["const"],)))
    if "enum" in schema and value not in schema["enum"]:
        found.append((where, "enum", (", ".join(map(str, schema["enum"])),)))
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            found.append((where, "empty", ()))
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            found.append((where, "pattern", (schema["pattern"],)))
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value < schema.get("minimum", value):
        found.append((where, "minimum", (schema["minimum"],)))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            found.append((where, "min_items", (schema["minItems"],)))
        for index, item in enumerate(value):
            if "items" in schema:
                found += problems(item, schema["items"], f"{where}[{index}]", root)
        key = schema.get("uniqueKeys")
        seen = [item.get(key) if key and isinstance(item, dict) else item for item in value]
        if (key or schema.get("uniqueItems")) and len(seen) != len({repr(item) for item in seen}):
            found.append((where, "duplicate", (key or "",)))
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                found.append((_join(where, name), "missing", ()))
        extra = schema.get("additionalProperties", True)
        names = schema.get("propertyNames", {}).get("pattern")
        for name, item in value.items():
            place = _join(where, name)
            if names and not re.fullmatch(names, name):
                found.append((place, "name", (names,)))
            if name in properties:
                found += problems(item, properties[name], place, root)
            elif extra is False:
                found.append((place, "unknown", ()))
            elif isinstance(extra, dict):
                found += problems(item, extra, place, root)
    return found


def _join(where: str, name: str) -> str:
    return f"{where}.{name}" if where else name


def described(found: list[tuple[str, str, tuple]]) -> list[str]:
    return [TEXTS[kind](where or "$", *args) for where, kind, args in found]


def schema(name: str) -> dict:
    with open(os.path.join(SCHEMAS, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)


def checked(value, name: str | dict, where: str = "") -> list[str]:
    return described(problems(value, schema(name) if isinstance(name, str) else name, where))
