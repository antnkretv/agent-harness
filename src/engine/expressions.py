"""Paths in the expressions ${{ ... }} of workflow files; the values they give are computed by the run."""

import re
from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple

_EXPRESSION = re.compile(r"\$\{\{(.+?)\}\}", re.DOTALL)
_STRING = re.compile(r'"[^"]*"')
# Точка после имени или скобки - поле найденного значения, а не корень.
_PATH = re.compile(r"(?<![\w.)\]-])\.([A-Za-z]\w*)(?:\.([a-z][a-z0-9-]*))?(?:\.output\.([A-Za-z0-9]+))?")


class ExprPath(NamedTuple):
    """Path of an expression: .<root>.<name>.output.<field>; a missing part is empty."""

    root: str
    name: str
    field: str

    def __str__(self) -> str:
        return "".join([f".{self.root}", *([f".{self.name}"] if self.name else []),
                        *([f".output.{self.field}"] if self.field else [])])


def is_expression(value: object) -> bool:
    """Tells whether the run computes the value, so a file cannot tell its type."""
    return isinstance(value, str) and "${{" in value


def paths(value: Any) -> Iterator[ExprPath]:
    """Returns every path in the expressions of a value."""
    if isinstance(value, str):
        for expression in _EXPRESSION.findall(value):
            yield from (ExprPath(*found) for found in _PATH.findall(_STRING.sub("", expression)))
    elif isinstance(value, (Mapping, list)):
        for item in value.values() if isinstance(value, Mapping) else value:
            yield from paths(item)


def input_of(value: object) -> str | None:
    """Returns the input a value passes on unchanged, as in ${{ .inputs.name }}."""
    found = re.fullmatch(r"\$\{\{\s*\.inputs\.([a-z][a-z0-9-]*)\s*\}\}", value) if isinstance(value, str) else None
    return found[1] if found else None
