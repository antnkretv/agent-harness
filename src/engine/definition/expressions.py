"""Paths and functions in the expressions ${{ ... }} of workflow files; the values they give are computed by the run."""

import re
from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple

# Аргументы и результат каждой - docs/engine/README.md, раздел "Выражения".
FUNCTIONS = ("len", "now", "pick", "procedure", "since")
"""Functions an expression may call."""

_EXPRESSION = re.compile(r"\$\{\{(.+?)\}\}", re.DOTALL)
_STRING = re.compile(r'"[^"]*"')
_CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\s*\(")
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
    yield from (ExprPath(*found) for text in _expressions(value) for found in _PATH.findall(text))


def calls(value: Any) -> Iterator[str]:
    """Returns the name of every function the expressions of a value call."""
    yield from (name for text in _expressions(value) for name in _CALL.findall(text))


def input_of(value: object) -> str | None:
    """Returns the input a value passes on unchanged, as in ${{ .inputs.name }}."""
    found = re.fullmatch(r"\$\{\{\s*\.inputs\.([a-z][a-z0-9-]*)\s*\}\}", value) if isinstance(value, str) else None
    return found[1] if found else None


def _expressions(value: Any) -> Iterator[str]:
    """Returns the text of every expression in a value without its strings."""
    if isinstance(value, str):
        yield from (_STRING.sub("", expression) for expression in _EXPRESSION.findall(value))
    elif isinstance(value, (Mapping, list)):
        for item in value.values() if isinstance(value, Mapping) else value:
            yield from _expressions(item)
