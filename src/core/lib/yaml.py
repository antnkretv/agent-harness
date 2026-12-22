"""YAML 1.2 core schema: reading, writing and edits that keep comments."""

import re
from collections.abc import Sequence
from typing import Any

from .vendor import yaml as _yaml

_BOOL = {"true": True, "false": False}
_TAG = "tag:yaml.org,2002:"


class YamlError(ValueError):
    """Text is not valid YAML."""


class _Loader(_yaml.SafeLoader):
    yaml_implicit_resolvers = {}


class _Dumper(_yaml.SafeDumper):
    yaml_implicit_resolvers = {}


# Разрешение типов YAML 1.2: on, off, yes, no и даты остаются строками.
for _name, _pattern, _first in (
    ("bool", r"true|True|TRUE|false|False|FALSE", "tTfF"),
    ("int", r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+", "-+0123456789"),
    ("float", r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?|[-+]?\.(inf|Inf|INF)|\.(nan|NaN|NAN)",
     "-+.0123456789"),
    ("null", r"~|null|Null|NULL|", "~nN"),
):
    for _class in (_Loader, _Dumper):
        _class.add_implicit_resolver(_TAG + _name, re.compile(f"^(?:{_pattern})$"),
                                     [*_first, ""] if _name == "null" else [*_first])


def _mapping(loader: _Loader, node: _yaml.MappingNode) -> dict[Any, Any]:
    seen = set()
    for key, _ in node.value:
        name = loader.construct_object(key, deep=True)
        if isinstance(name, (list, dict)):
            raise _yaml.MarkedYAMLError(None, None, "a key must be a scalar", key.start_mark)
        if name in seen:
            raise _yaml.MarkedYAMLError(None, None, f"duplicate key {name}", key.start_mark)
        seen.add(name)
    return loader.construct_mapping(node, deep=True)


def _int(loader: _Loader, node: _yaml.Node) -> int:
    text = loader.construct_scalar(node)
    return int(text, 0) if text.startswith(("0o", "0x")) else int(text)


def _float(loader: _Loader, node: _yaml.Node) -> float:
    return float(loader.construct_scalar(node).lower().replace(".inf", "inf").replace(".nan", "nan"))


_Loader.add_constructor(_TAG + "map", _mapping)
_Loader.add_constructor(_TAG + "int", _int)
_Loader.add_constructor(_TAG + "float", _float)
_Loader.add_constructor(_TAG + "bool", lambda loader, node: _BOOL[loader.construct_scalar(node).lower()])


def _describe(error: _yaml.YAMLError) -> str:
    if isinstance(error, _yaml.MarkedYAMLError):
        place = f"line {error.problem_mark.line + 1}: " if error.problem_mark else ""
        text = " ".join((error.problem or "invalid YAML").split())
        # Значение без кавычек, которое начинается с ! или *, читается тегом или ссылкой: это бывает секрет.
        if text.startswith(("could not determine a constructor", "found undefined alias")):
            text = "a value that starts with ! or * needs quotes"
        return place + text
    return " ".join(str(error).split())


def load(text: str) -> Any:
    """Returns the single document of the text."""
    try:
        loader = _Loader(text)
        try:
            return loader.get_single_data()
        finally:
            loader.dispose()
    except (_yaml.YAMLError, RecursionError) as error:
        raise YamlError(_describe(error) if isinstance(error, _yaml.YAMLError) else "nesting is too deep") from None


def dump(data: Any) -> str:
    """Returns the data as block YAML."""
    return _yaml.dump(data, Dumper=_Dumper, default_flow_style=False, width=float("inf"), allow_unicode=True,
                      sort_keys=False)


def _inline(value: Any) -> str:
    text = _yaml.dump(value, Dumper=_Dumper, default_flow_style=True, width=float("inf"), allow_unicode=True,
                      sort_keys=False)
    return text.removesuffix("\n").removesuffix("\n...")


def _merged(data: Any, path: Sequence[str], value: Any) -> dict[str, Any]:
    result = dict(data) if isinstance(data, dict) else {}
    result[path[0]] = _merged(result.get(path[0]), path[1:], value) if len(path) > 1 else value
    return result


def _edited(text: str, path: Sequence[str], value: Any) -> str:
    loader = _Loader(text)
    node = loader.get_single_node()
    loader.dispose()
    rest = list(path)
    while isinstance(node, _yaml.MappingNode) and rest:
        child = next((item for key, item in node.value if key.value == rest[0]), None)
        if child is None:
            break
        node, rest = child, rest[1:]
    if node is None:
        return text
    if not rest or not isinstance(node, _yaml.MappingNode):
        for name in reversed(rest):
            value = {name: value}
        end = node.start_mark.index + len(text[node.start_mark.index:node.end_mark.index].rstrip())
        return text[:node.start_mark.index] + _inline(value) + text[end:]
    for name in reversed(rest[1:]):
        value = {name: value}
    entry = f"{_inline(rest[0])}: {_inline(value)}"
    if node.flow_style:
        end = node.end_mark.index - 1
        return text[:end].rstrip() + (", " if node.value else "") + entry + text[end:]
    # конец блока у разборщика захватывает комментарии после него, поэтому берется последний вложенный узел
    last = node
    while last.value and isinstance(last.value, list) and text[last.start_mark.index] not in "{[":
        last = last.value[-1][1] if isinstance(last, _yaml.MappingNode) else last.value[-1]
    end = text.find("\n", last.start_mark.index + len(text[last.start_mark.index:last.end_mark.index].rstrip()))
    head, tail = (text, "") if end < 0 else (text[:end], text[end + 1:])
    return f"{head}\n{' ' * node.start_mark.column}{entry}\n{tail}"


def set_value(text: str, path: Sequence[str], value: Any) -> str:
    """Returns the text with the value at the key path; comments stay unless the layout cannot be edited in place."""
    expected = _merged(load(text), path, value)
    try:
        edited = _edited(text, path, value)
        if load(edited) == expected:
            return edited
    except (YamlError, _yaml.YAMLError):
        pass
    return dump(expected)
