"""Paths in the expressions ${{ ... }} of workflow files; the values they give are computed by the run."""

import re
from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple

_EXPRESSION = re.compile(r"\$\{\{(.+?)\}\}", re.DOTALL)
_STRING = re.compile(r'"[^"]*"')
# Точка после имени или скобки - поле найденного значения, а не корень.
_PATH = re.compile(r"(?<![\w.)\]-])\.([A-Za-z]\w*)(?:\.([a-z][a-z0-9-]*)((?:\.[A-Za-z][\w-]*)*))?")


class ExprPath(NamedTuple):
    """Path of an expression: .<root>.<name>.<field>; a missing part is empty, rest is all that follows the name."""

    root: str
    name: str
    rest: str

    def __str__(self) -> str:
        return f".{self.root}.{self.name}{self.rest}" if self.name else f".{self.root}"

    @property
    def field(self) -> str:
        """First field after the name."""
        return self.rest.partition(".")[2].partition(".")[0]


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
