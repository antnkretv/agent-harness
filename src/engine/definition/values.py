"""Values of the expressions of workflow files."""

import json
import re
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from ..messages import msg
from .expressions import EXPRESSION

Roots = Mapping[str, Callable[[], Any]]
"""Root of a path to what gives its value, which is asked only when an expression takes it."""

Functions = Mapping[str, Callable[..., Any]]
"""Functions that need the run."""

_TOKEN = re.compile(r"""\s*(?:(?P<string>"(?:[^"\\]|\\.)*")|(?P<number>[0-9]+)|(?P<path>(?:\.[A-Za-z][\w-]*)+)|(?P<name>[A-Za-z_]\w*)
                        |(?P<sign>&&|\|\||[=!<>]=|[!<>?:+(),]))""", re.VERBOSE)
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


class ExpressionError(ValueError):
    """Expression without a value."""


class _Expression:
    """One expression between ${{ and }}."""

    def __init__(self, text: str, roots: Roots, functions: Functions) -> None:
        self._text = text.strip()
        self._roots = roots
        self._functions: Functions = {"len": len, "now": now, "pick": _pick, "since": since, **functions}
        self._tokens = list(_tokens(self._text))
        self._at = 0
        self._dead = 0   # внутри ветки, которую не берут: ее значения не считают

    def value(self) -> Any:
        """Returns the value."""
        found = self._choice()
        if self._at < len(self._tokens):
            raise self._broken()
        return found

    def _choice(self) -> Any:
        condition = self._either()
        if not self._take("?"):
            return condition
        first = self._branch(self._choice, alive=bool(condition))
        self._need(":")
        second = self._branch(self._choice, alive=not condition)
        return first if condition else second

    def _either(self) -> Any:
        found = self._both()
        while self._take("||"):
            other = self._branch(self._both, alive=not found)
            found = bool(found) or bool(other)
        return found

    def _both(self) -> Any:
        found = self._equal()
        while self._take("&&"):
            other = self._branch(self._equal, alive=bool(found))
            found = bool(found) and bool(other)
        return found

    def _equal(self) -> Any:
        found = self._compared()
        while sign := self._take("==", "!="):
            other = self._compared()
            same = type(found) is type(other) and found == other
            found = same if sign == "==" else not same
        return found

    def _compared(self) -> Any:
        found = self._sum()
        if sign := self._take("<=", ">=", "<", ">"):
            other = self._sum()
            if self._dead:
                return None
            self._same(found, other, sign)
            return {"<": found < other, ">": found > other, "<=": found <= other, ">=": found >= other}[sign]
        return found

    def _sum(self) -> Any:
        found = self._single()
        while self._take("+"):
            other = self._single()
            if self._dead:
                continue
            self._same(found, other, "+")
            found = found + other
        return found

    def _single(self) -> Any:
        if self._take("!"):
            return not self._single()
        if self._at == len(self._tokens):
            raise self._broken()
        kind, text = self._tokens[self._at]
        self._at += 1
        if kind == "string":
            try:
                return json.loads(text, strict=False)
            except ValueError:
                raise self._broken() from None
        if kind == "number":
            return int(text)
        if kind == "path":
            return self._path(text)
        if text == "(":
            found = self._choice()
            self._need(")")
            return self._fields(found)
        if kind != "name":
            raise self._broken()
        if self._take("("):
            return self._fields(self._call(text))
        if text not in ("true", "false", "null"):
            raise self._broken()
        return {"true": True, "false": False, "null": None}[text]

    def _call(self, name: str) -> Any:
        given = []
        while not self._take(")"):
            given.append(self._choice())
            if not self._take(","):
                self._need(")")
                break
        if self._dead:
            return None
        if name not in self._functions:
            raise self._broken()
        if None in given:
            raise ExpressionError(msg("expression_null", name, self._text))
        try:
            return self._functions[name](*given)
        except (AttributeError, TypeError) as error:
            raise ExpressionError(f"{self._text}: {error}") from None

    # Путь через null - тоже null.
    def _path(self, text: str) -> Any:
        """Returns the value of a path like .inputs.name."""
        if self._dead:
            return None
        root, *names = text[1:].split(".")
        if root not in self._roots:
            raise ExpressionError(msg("path_unknown", text))
        return _inside(self._roots[root](), names)

    # Поле значения в скобках.
    def _fields(self, found: Any) -> Any:
        """Returns a field of a value in brackets."""
        if self._at < len(self._tokens) and self._tokens[self._at][0] == "path":
            self._at += 1
            return _inside(found, self._tokens[self._at - 1][1][1:].split("."))
        return found

    def _branch(self, part: Callable[[], Any], alive: bool) -> Any:
        """Reads a part whose value counts only when it is alive."""
        self._dead += not alive
        try:
            return part()
        finally:
            self._dead -= not alive

    def _same(self, one: Any, other: Any, sign: str) -> None:
        """Refuses an operation on null or on values of different types."""
        if one is None or other is None:
            raise ExpressionError(msg("expression_null", sign, self._text))
        if type(one) is not type(other) or not isinstance(one, (str, int, list)) or isinstance(one, bool):
            raise ExpressionError(msg("expression_types", sign, self._text))

    def _take(self, *signs: str) -> str | None:
        """Goes over the next token when it is one of the signs."""
        if self._at < len(self._tokens) and self._tokens[self._at][0] == "sign" and self._tokens[self._at][1] in signs:
            self._at += 1
            return self._tokens[self._at - 1][1]
        return None

    def _need(self, sign: str) -> None:
        if not self._take(sign):
            raise self._broken()

    def _broken(self) -> ExpressionError:
        return ExpressionError(msg("expression_broken", self._text))


# Одно выражение сохраняет тип, внутри текста значение становится текстом, null - пустым.
def render(value: Any, roots: Roots, functions: Functions) -> Any:
    """Replaces the expressions in a value of a workflow file."""
    if isinstance(value, Mapping):
        return {key: render(item, roots, functions) for key, item in value.items()}
    if isinstance(value, list):
        return [render(item, roots, functions) for item in value]
    if not isinstance(value, str) or "${{" not in value:
        return value
    whole = EXPRESSION.fullmatch(value.strip())
    if whole and "${{" not in whole[1]:
        return _Expression(whole[1], roots, functions).value()
    return EXPRESSION.sub(lambda found: text(_Expression(found[1], roots, functions).value()), value)


def holds(condition: str | None, roots: Roots, functions: Functions) -> bool:
    """Tells whether a condition is true or absent."""
    return condition is None or bool(render(condition, roots, functions))


def text(value: Any) -> str:
    """Returns a value inside a text."""
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def seconds(duration: str) -> float:
    """Returns the seconds of a duration like 45m."""
    if not re.fullmatch(r"[0-9]+[smhd]", duration):
        raise ExpressionError(msg("expression_duration", duration))
    try:
        return timedelta(**{_UNITS[duration[-1]]: int(duration[:-1])}).total_seconds()
    except OverflowError:
        raise ExpressionError(msg("expression_duration", duration)) from None


def now() -> str:
    """Returns the UTC time the way events have it."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def since(time: str, duration: str) -> bool:
    """Tells whether the duration has passed since a time."""
    try:
        start = datetime.fromisoformat(time)
    except ValueError:
        raise ExpressionError(msg("expression_time", time)) from None
    start = start if start.tzinfo else start.replace(tzinfo=UTC)
    return (datetime.now(UTC) - start).total_seconds() >= seconds(duration)


# Объект без названного поля пропускается.
def _pick(items: list[Any], *names: str) -> list[dict[str, Any]]:
    """Returns the objects of a list with the named fields only."""
    found = [{name: item.get(name) for name in names} for item in items]
    return [item for item in found if all(value not in (None, "") for value in item.values())]


def _tokens(text: str) -> Iterator[tuple[str, str]]:
    """Splits an expression into tokens with their kinds."""
    at = 0
    while at < len(text):
        found = _TOKEN.match(text, at)
        if not found or not found.lastgroup:
            raise ExpressionError(msg("expression_broken", text))
        yield found.lastgroup, found[found.lastgroup]
        at = found.end()


def _inside(value: Any, names: list[str]) -> Any:
    """Returns the value at names inside an object."""
    for name in names:
        value = value.get(name) if isinstance(value, Mapping) else None
    return value
