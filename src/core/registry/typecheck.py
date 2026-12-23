"""Check of JSON values against types.py of parts and modules."""

import importlib
import re
import types
import typing
from typing import Any, Literal, Union, get_args, get_origin

from ..messages import msg
from .declarations import running

_NAMES: dict[str, Any] = {"string": str, "int": int, "bool": bool, "list": list[Any], "map": dict[str, Any],
                          "Any": Any}


def problem(value: Any, hint: Any, path: str = "") -> str | None:
    """Returns the first mismatch between a JSON value and a type; None when the value fits."""
    origin, args = get_origin(hint), get_args(hint)
    if hint is Any:
        return None
    if origin in (Union, types.UnionType):
        return _union_problem(value, args, path)
    if origin is Literal:
        fits = any(value == item and isinstance(value, bool) == isinstance(item, bool) for item in args)
        return None if fits else _at(path, msg("must_be_one_of", ", ".join(map(str, args))))
    if origin is not None and typing.is_typeddict(origin):
        return _dict_problem(value, origin, dict(zip(origin.__parameters__, args, strict=True)), path)
    if typing.is_typeddict(hint):
        return _dict_problem(value, hint, {}, path)
    if origin is list:
        if not isinstance(value, list):
            return _at(path, msg("must_be", "list"))
        return _first(problem(item, args[0], f"{path}.{i}" if path else str(i)) for i, item in enumerate(value))
    if origin is dict:
        if not isinstance(value, dict):
            return _at(path, msg("must_be", "object"))
        return _first(problem(item, args[1], f"{path}.{key}" if path else str(key)) for key, item in value.items())
    expected = type(None) if hint is None else hint
    fits = isinstance(value, (int, float) if expected is float else expected)
    if isinstance(value, bool) and expected is not bool:
        fits = False
    return None if fits else _at(path, msg("must_be", "null" if hint is None else getattr(hint, "__name__", hint)))


def named(name: str, module: str | types.ModuleType | None) -> Any:
    """Returns a type by its name from the API of a part or from types.py of the module, given by its id or imported."""
    # Общие типы первыми: types.py модуля может импортировать часть, которой в выпуске нет.
    places: list[str | types.ModuleType] = [
        f"{part.id}.api.types" for part in running().parts.values() if (part.dir / "api" / "types.py").is_file()]
    places += [f"modules.{module}.types" if isinstance(module, str) else module] if module is not None else []
    for place in places:
        found = importlib.import_module(place) if isinstance(place, str) else place
        if hasattr(found, name):
            return getattr(found, name)
    raise AttributeError(name)


def short(spec: str, module: str | types.ModuleType | None = None) -> Any:
    """Returns the type of a short notation such as list[string], enum[a, b] or a type name."""
    if spec in _NAMES:
        return _NAMES[spec]
    found = re.fullmatch(r"(list|map|enum)\[(.+)\]", spec)
    if not found:
        return named(spec, module)
    kind = found[1]
    if kind == "enum":
        return Literal[tuple(part.strip() for part in found[2].split(","))]
    if kind == "list":
        return list[short(found[2], module)]  # type: ignore[misc]
    return dict[str, short(found[2].partition(",")[2].strip(), module)]  # type: ignore[misc]


def _union_problem(value: Any, variants: tuple[Any, ...], path: str) -> str | None:
    found = [problem(value, variant, path) for variant in variants]
    if None in found:
        return None
    if isinstance(value, dict):
        # У объединения с тегом причину называет вариант, чей тег совпал.
        for variant, text in zip(variants, found, strict=True):
            hints = typing.get_type_hints(get_origin(variant) or variant) if isinstance(variant, type) or \
                get_origin(variant) else {}
            tags = {key: hint for key, hint in hints.items() if get_origin(hint) is Literal and key in value}
            if tags and all(problem(value[key], hint) is None for key, hint in tags.items()):
                return text
    return _at(path, msg("no_form"))


def _at(path: str, text: str) -> str:
    return f"{path} {text}" if path else text


def _dict_problem(value: Any, hint: Any, variables: dict[Any, Any], path: str) -> str | None:
    if not isinstance(value, dict):
        return _at(path, msg("must_be", "object"))
    hints = typing.get_type_hints(hint)
    prefix = f"{path}." if path else ""
    for key in sorted(hint.__required_keys__):
        if key not in value:
            return _at(f"{prefix}{key}", msg("is_required"))
    for key, item in value.items():
        if key not in hints:
            return _at(f"{prefix}{key}", msg("key_unknown"))
        found = problem(item, variables.get(hints[key], hints[key]), f"{prefix}{key}")
        if found:
            return found
    return None


def _first(problems: typing.Iterable[str | None]) -> str | None:
    return next((text for text in problems if text), None)
