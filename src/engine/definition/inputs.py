"""Checks of the inputs of workflows and stages shared by doctor checks and commands."""

import json
import re
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from core.config.effective import Config
from core.registry.declarations import Owner
from core.registry.typecheck import problem, short

from ..messages import msg

# Имена типов из схем файлов в краткой записи типов ядра, остальные совпадают.
_TYPES = {"boolean": "bool", "integer": "int"}


def short_type(spec: Any) -> str:
    """Returns the type of an input in the short notation."""
    name: str = _rule(spec)["type"]
    return _TYPES.get(name, name)


def short_flags(inputs: Mapping[str, Any]) -> dict[str, str]:
    """Returns names of inputs by the letters of their short flags."""
    return {_rule(spec)["alias"]: name for name, spec in inputs.items() if "alias" in _rule(spec)}


def always(spec: Any) -> bool:
    """Tells whether a workflow input has a value in every run: an empty string is none."""
    return _rule(spec).get("default") != ""


def apart(inputs: Mapping[str, Any]) -> str | None:
    """Returns the name of the input that gives a run its own working copy."""
    return next((name for name, spec in inputs.items() if _rule(spec).get("apart")), None)


def task_inputs(inputs: Mapping[str, Any]) -> list[str]:
    """Returns the names of the inputs that name the task of a run."""
    return [name for name, spec in inputs.items() if _rule(spec).get("task")]


# shown - как вход называет человек.
def input_problem(inputs: Mapping[str, Any], name: str, value: object, shown: str) -> str | None:
    """Checks a value of an input of a workflow or a stage."""
    if name not in inputs:
        return msg("input_unknown", shown)
    rule = _rule(inputs[name])
    if "enum" in rule:
        return problem(value, Literal[tuple(rule["enum"])], shown)
    text = problem(value, short(short_type(rule)), shown)
    if text is None and "pattern" in rule and not re.search(rule["pattern"], str(value)):
        text = msg("input_pattern", shown, rule["pattern"])
    return text


def default_problems(inputs: Mapping[str, Any], where: str) -> Iterator[str]:
    """Names defaults that their own inputs do not take."""
    for name, spec in inputs.items():
        rule = _rule(spec)
        text = input_problem(inputs, name, rule["default"], f"{where}.{name}.default") if "default" in rule else None
        if text:
            yield text


# Значение типа с частями - JSON. Не текст и текст, который не подошел, остаются как есть: их назовет проверка.
def typed(types: Mapping[str, str], given: Mapping[str, object]) -> dict[str, Any]:
    """Turns texts into values of the types in the short notation."""
    def convert(type_: str | None, text: str) -> Any:
        if type_ is None or type_ == "string" or type_.startswith("enum["):
            return text
        if type_ == "int":
            return int(text) if re.fullmatch(r"-?[0-9]+", text) else text
        if type_ == "bool":
            return {"true": True, "false": False}.get(text, text)
        try:
            return json.loads(text)
        except ValueError:
            return text

    return {name: convert(types.get(name), value) if isinstance(value, str) else value for name, value in given.items()}


def input_values(config: Config, workflow: Owner, given: Mapping[str, Any]) -> dict[str, Any]:
    """Returns values of workflow inputs known before the run: given ones, then the config, then defaults."""
    configured = config.values.at(("workflows", workflow.id, "inputs")) or {}
    return {name: {**configured, **given}.get(name, _rule(spec).get("default"))
            for name, spec in workflow.data.get("inputs", {}).items()}


def input_needs(config: Config, workflow: Owner, given: Mapping[str, Any] | None = None) -> Iterator[str]:
    """Names workflow input values that need a module which is missing or off in the install mode."""
    inputs = workflow.data.get("inputs", {})
    for name, value in input_values(config, workflow, given or {}).items():
        module = _rule(inputs[name]).get("needs", {}).get(value)
        if module and not config.active(module):
            yield msg("input_needs_module", name, value, workflow.id, module)


def input_expects(inputs: Mapping[str, Any], values: Mapping[str, Any]) -> Iterator[str]:
    """Names inputs and data that do not fit the value of an input."""
    for name, spec in inputs.items():
        expects = _rule(spec).get("expects")
        value = values.get(name)
        text = str(value).lower() if isinstance(value, bool) else value
        for other, pattern in expects.get(text, {}).items() if expects else ():
            if not re.search(pattern, str(values.get(other) or "")):
                if pattern == "^$":
                    yield msg("input_excess", f"--{other}", name, text)
                else:
                    yield msg("input_or", name, other) if text == "" and not values.get(other) else msg("input_expected", f"--{other}", pattern, name, text)


# Краткая форма - только тип.
def _rule(spec: Any) -> Mapping[str, Any]:
    """Returns the fields of an input."""
    return spec if isinstance(spec, dict) else {"type": spec}
