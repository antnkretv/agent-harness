"""Contract of an agent step and the form of its report."""

import types
import typing
from collections.abc import Iterator, Mapping
from typing import Any, Literal, NamedTuple, Union, get_args, get_origin

from core.config.effective import Config
from core.context import texts
from core.lib import yaml
from core.lib.json_schema import describe
from core.lib.refusal import INVALID, Refusal
from core.registry.typecheck import problem, short

from ..messages import msg


class Contract(NamedTuple):
    """Contract of a step."""

    text: str
    files: list[str]
    common: list[str]               # общие поля отчета, которые ждет шаг
    fields: dict[str, dict[str, Any]]


def contract(config: Config, name: str) -> Contract:
    """Reads the contract of a step."""
    parts = texts.find(config, "prompt", name)
    if not parts:
        raise Refusal(INVALID, msg("step_prompt_missing", name))
    head, body = _split(parts[0].text)
    form = dict((yaml.load(head) or {}).get("report") or {}) if head else {}
    common = form.pop("common", [])
    text = texts.joined([texts.Part(parts[0].file, body.strip()), *parts[1:]])
    return Contract(text.strip(), [str(part.file) for part in parts], common, form)


# Поле формы, которого в отчете нет, выражение прочло бы как null.
def report_problem(config: Config, report: Any, form: Contract) -> str | None:
    """Returns the first mismatch between a report and its form."""
    wrong = config.registry.release.schemas.check(report, "step-report")
    if wrong:
        return describe(wrong)
    if "paths" in form.common and "paths" not in report:   # без него шаги до первого диффа остались бы без правил проекта
        return msg("paths_missing")
    return next(_mismatches(report.get("data", {}), form.fields), None)


# Имя типа агенту ничего не говорит: поля он узнал бы только из отказов.
def shown(hint: Any) -> str:
    """Returns a type of a report the way its form prints it, objects with their fields."""
    origin, args = get_origin(hint), get_args(hint)
    if typing.is_typeddict(hint):
        fields = typing.get_type_hints(hint).items()
        return "{" + ", ".join(f"{name}{'' if name in hint.__required_keys__ else '?'}: {shown(item)}" for name, item in fields) + "}"
    if origin is Literal:
        return " | ".join(map(str, args))
    if origin in (Union, types.UnionType):
        return " | ".join(map(shown, args))
    if origin is list:
        return f"[{shown(args[0])}]"
    if origin is dict:
        return f"{{<key>: {shown(args[1])}}}"
    return getattr(hint, "__name__", str(hint))


def _split(text: str) -> tuple[str, str]:
    """Splits a contract into its header and its body."""
    if not text.startswith("---\n"):
        return "", text
    head, _, body = text[4:].partition("\n---\n")
    return head, body


def _mismatches(given: Mapping[str, Any], fields: Mapping[str, Mapping[str, Any]]) -> Iterator[str]:
    yield from (msg("report_field_unknown", name) for name in given if name not in fields)
    for name, spec in fields.items():
        if name not in given:
            yield msg("report_field_missing", name, spec.get("description", spec["type"]))
        elif text := problem(given[name], short(spec["type"]), f"data.{name}"):
            yield text
        elif "items" in spec:
            for path, item in _items(given[name], f"data.{name}", spec["type"]):
                yield from _item_problems(item, spec["items"], path)


# Поля объектов стоят у списка, у списков по ключу и у самого объекта.
def _items(value: Any, path: str, type_: str) -> Iterator[tuple[str, Any]]:
    """Returns the objects whose fields the form lists."""
    if type_ == "map":
        yield path, value
    elif isinstance(value, list):
        yield from ((f"{path}.{number}", item) for number, item in enumerate(value))
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _items(item, f"{path}.{key}", "list")


def _item_problems(item: Any, fields: Mapping[str, str], path: str) -> Iterator[str]:
    if text := problem(item, dict[str, Any], path):
        yield text
        return
    yield from (msg("report_field_unknown", f"{path}.{name}") for name in item if name not in fields)
    yield from (text for name, type_ in fields.items() if name in item
                and (text := problem(item[name], short(type_), f"{path}.{name}")))
