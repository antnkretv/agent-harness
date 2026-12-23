"""JSON Schema 2020-12 validation for the keywords used in schemas/ of the kit."""

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit
from ..messages import msg
from ..refusal import damaged

Problem = tuple[str, str]
"""Dotted path of the value and what is wrong with it."""

_TYPES: dict[str, Callable[[Any], bool]] = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}

_PASSIVE = {"$schema", "$id", "$comment", "$defs", "title", "description", "default", "x-layer",
                "$ref", "type", "then", "else"}


def _is_date(text: str) -> bool:
    try:
        return bool(date.fromisoformat(text))
    except ValueError:
        return False


def _is_uri(text: str) -> bool:
    try:
        return bool(urlsplit(text).scheme)
    except ValueError:
        return False


_FORMATS: dict[str, Callable[[str], bool]] = {
    "date": _is_date,
    "date-time": lambda v: bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", v)),
    "uri": _is_uri,
}


class Schemas:
    """Schemas of one release, addressed by $id; a part adds its own schemas and keys to schemas of the same name."""

    def __init__(self, release: Path, parts: Iterable[str] = ()) -> None:
        self._release = release
        self._parts = ("core", *parts)
        self._load = lru_cache(maxsize=None)(self._read)

    def resolve(self, ref: str, root: str) -> tuple[dict[str, Any], str]:
        """Returns the schema a $ref points to and the name of its file."""
        file, _, pointer = ref.partition("#")
        name = file.rpartition(":")[2] or root
        node: Any = self._load(name)
        for part in pointer.split("/")[1:]:
            node = node[part.replace("~1", "/").replace("~0", "~")]
        return node, name

    def check(self, value: Any, ref: str) -> list[Problem]:
        """Returns problems of the value against <file>#<pointer>, for example config or core#/$defs/events."""
        schema, root = self.resolve(f":{ref}", "")
        return list(self._check(value, schema, root, ""))

    def _read(self, name: str) -> dict[str, Any]:
        schema: dict[str, Any] = {}
        for part in self._parts:
            file = f"{part}/schemas/{name}.schema.json"
            try:
                schema = _extended(schema, json.loads((self._release / file).read_text(encoding="utf-8")))
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as error:
                raise damaged(self._release, file, error) from None
        if not schema:
            raise damaged(self._release, "core/schemas", msg("file_missing", f"{name}.schema.json"))
        return schema

    def _passes(self, value: Any, schema: Any, root: str) -> bool:
        return next(self._check(value, schema, root, ""), None) is None

    def _check(self, value: Any, schema: Any, root: str, path: str) -> Iterator[Problem]:
        if isinstance(schema, bool):
            if not schema:
                yield path, msg("not_allowed")
            return
        if "$ref" in schema:
            yield from self._check(value, *self.resolve(schema["$ref"], root), path)
        expected = schema.get("type")
        if expected is not None:
            names = [expected] if isinstance(expected, str) else expected
            if not any(_TYPES[name](value) for name in names):
                yield path, msg("must_be", " or ".join(names))
                return
        for keyword, rule in schema.items():
            if keyword in _KEYWORDS:
                kind, check = _KEYWORDS[keyword]
                if kind is None or _TYPES[kind](value):
                    yield from check(self, value, rule, _At(schema, root, path))
            elif keyword not in _PASSIVE:
                raise NotImplementedError(msg("keyword_unknown", keyword))

    def _properties(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        for key, schema in rule.items():
            if key in value:
                yield from self._check(value[key], schema, at.root, at.join(key))

    def _patterns(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        for pattern, schema in rule.items():
            for key in value:
                if re.search(pattern, key):
                    yield from self._check(value[key], schema, at.root, at.join(key))

    def _additional(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        for key, item in value.items():
            if member_schemas(at.schema, key, declared_only=True):
                continue
            if rule is False:
                yield at.join(key), msg("key_unknown")
            else:
                yield from self._check(item, rule, at.root, at.join(key))

    def _names(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        yield from ((at.join(key), msg("key_invalid")) for key in value if not self._passes(key, rule, at.root))

    def _items(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        for index, item in enumerate(value):
            yield from self._check(item, rule, at.root, at.join(index))

    def _all_of(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        for schema in rule:
            yield from self._check(value, schema, at.root, at.path)

    def _one_of(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        passed = sum(self._passes(value, schema, at.root) for schema in rule)
        if passed == 0:
            yield from self._closest(value, rule, at)
        elif passed > 1:
            yield at.path, msg("many_forms")

    def _any_of(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        if not any(self._passes(value, schema, at.root) for schema in rule):
            yield from self._closest(value, rule, at)

    def _closest(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        """Problems of the variant whose own type fits the value, otherwise one general problem."""
        for schema in rule:
            target, root = self.resolve(schema["$ref"], at.root) if "$ref" in schema else (schema, at.root)
            kind = target.get("type")
            if isinstance(kind, str) and _TYPES[kind](value):
                yield from self._check(value, target, root, at.path)
                return
        yield at.path, msg("no_form")

    def _not(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        if self._passes(value, rule, at.root):
            required = rule.get("required")
            yield at.path, msg("must_not_have", ", ".join(required)) if required else msg("not_allowed")

    def _if(self, value: Any, rule: Any, at: "_At") -> Iterator[Problem]:
        branch = at.schema.get("then" if self._passes(value, rule, at.root) else "else")
        if branch is not None:
            yield from self._check(value, branch, at.root, at.path)


class _At(NamedTuple):
    """Place of a keyword: its schema, the schema file and the path of the value."""

    schema: Mapping[str, Any]
    root: str
    path: str

    def join(self, key: object) -> str:
        return f"{self.path}.{key}" if self.path else str(key)


_Check = Callable[[Schemas, Any, Any, _At], Iterator[Problem]]


def _simple(fails: Callable[[Any, Any], bool], text: Callable[[Any], str]) -> _Check:
    def check(schemas: Schemas, value: Any, rule: Any, at: _At) -> Iterator[Problem]:
        if fails(value, rule):
            yield at.path, text(", ".join(map(str, rule)) if isinstance(rule, list) else rule)
    return check


def _required(schemas: Schemas, value: Any, rule: Any, at: _At) -> Iterator[Problem]:
    yield from ((at.join(key), msg("is_required")) for key in rule if key not in value)


def _dependent(schemas: Schemas, value: Any, rule: Any, at: _At) -> Iterator[Problem]:
    for key in value.keys() & rule.keys():
        yield from _required(schemas, value, rule[key], at)


# тип значения, к которому ключевое слово применимо, и проверка
_KEYWORDS: dict[str, tuple[str | None, _Check]] = {
    "const": (None, _simple(lambda v, rule: not _same(v, rule), lambda rule: msg("must_be", rule))),
    "enum": (None, _simple(lambda v, rule: not any(_same(v, item) for item in rule),
                            lambda rule: msg("must_be_one_of", rule))),
    "pattern": ("string", _simple(lambda v, rule: not re.search(rule, v), lambda rule: msg("must_match", rule))),
    "format": ("string", _simple(lambda v, rule: not _FORMATS[rule](v), lambda rule: msg("must_be_a", rule))),
    "minLength": ("string", _simple(lambda v, rule: len(v) < rule, lambda rule: msg("min_length", rule))),
    "minimum": ("number", _simple(lambda v, rule: v < rule, lambda rule: msg("minimum", rule))),
    "minItems": ("array", _simple(lambda v, rule: len(v) < rule, lambda rule: msg("min_items", rule))),
    "uniqueItems": ("array", _simple(lambda v, rule: any(_same(a, b) for i, a in enumerate(v) for b in v[:i]),
                                     lambda _: msg("unique_items"))),
    "items": ("array", Schemas._items),
    "required": ("object", _required),
    "dependentRequired": ("object", _dependent),
    "properties": ("object", Schemas._properties),
    "patternProperties": ("object", Schemas._patterns),
    "additionalProperties": ("object", Schemas._additional),
    "propertyNames": ("object", Schemas._names),
    "allOf": (None, Schemas._all_of),
    "anyOf": (None, Schemas._any_of),
    "oneOf": (None, Schemas._one_of),
    "not": (None, Schemas._not),
    "if": (None, Schemas._if),
}


def member_schemas(schema: Mapping[str, Any], key: str, *, declared_only: bool = False) -> list[Any]:
    """Returns the schemas that describe a key of an object."""
    found = [schema["properties"][key]] if key in schema.get("properties", {}) else []
    found += [sub for pattern, sub in schema.get("patternProperties", {}).items() if re.search(pattern, key)]
    if not found and not declared_only and isinstance(schema.get("additionalProperties"), dict):
        found = [schema["additionalProperties"]]
    return found


def describe(problems: list[Problem]) -> str:
    """Returns the first problem as one phrase."""
    path, text = problems[0]
    return f"{path} {text}" if path else text


def _extended(base: dict[str, Any], extra: Any, path: tuple[str, ...] = ()) -> dict[str, Any]:
    """Adds keys to a schema; a key of properties and a keyword that are already there may not be repeated."""
    if not isinstance(extra, dict):
        raise ValueError(msg("must_be", "object"))
    result = dict(base)
    for key, value in extra.items():
        old = result.get(key)
        if key not in result:
            result[key] = value
        elif isinstance(old, dict) and isinstance(value, dict) and path[-1:] != ("properties",):
            result[key] = _extended(old, value, (*path, key))
        else:
            raise ValueError(msg("schema_key_twice", ".".join((*path, key))))
    return result


# true и 1 в JSON разные значения, а в Python равны
def _same(left: Any, right: Any) -> bool:
    return bool(left == right) and isinstance(left, bool) == isinstance(right, bool)
