"""Checks of the inputs of workflows and stages shared by doctor checks and commands."""

import re
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from core.config.effective import Config
from core.registry.declarations import Owner
from core.registry.typecheck import problem, short

from .messages import msg

# Имена типов из схем файлов в краткой записи типов ядра, остальные совпадают.
_TYPES = {"boolean": "bool", "integer": "int"}


def _rule(spec: Any) -> Mapping[str, Any]:
    """Returns the fields of an input; the short form is the type alone."""
    return spec if isinstance(spec, dict) else {"type": spec}


def input_problem(inputs: Mapping[str, Any], name: str, value: object, shown: str) -> str | None:
    """Checks a value of an input of a workflow or a stage; shown is what a person calls the input."""
    if name not in inputs:
        return msg("input_unknown", shown)
    rule = _rule(inputs[name])
    if "enum" in rule:
        return problem(value, Literal[tuple(rule["enum"])], shown)
    text = problem(value, short(_TYPES.get(rule["type"], rule["type"])), shown)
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


def typed(inputs: Mapping[str, Any], given: Mapping[str, str]) -> dict[str, Any]:
    """Turns texts of the command line into the types of the inputs; a text that does not fit stays for the check."""
    def convert(name: str, text: str) -> Any:
        type_ = _rule(inputs.get(name))["type"]
        if type_ == "integer" and re.fullmatch(r"-?[0-9]+", text):
            return int(text)
        return {"true": True, "false": False}.get(text, text) if type_ == "boolean" else text

    return {name: convert(name, text) for name, text in given.items()}


def _values(config: Config, workflow: Owner, given: Mapping[str, Any]) -> dict[str, Any]:
    """Returns values of workflow inputs known before the run: given ones, then the config, then defaults."""
    configured = config.values.at(("workflows", workflow.id, "inputs")) or {}
    return {name: {**configured, **given}.get(name, _rule(spec).get("default"))
            for name, spec in workflow.data.get("inputs", {}).items()}


def input_needs(config: Config, workflow: Owner, given: Mapping[str, Any] | None = None) -> Iterator[str]:
    """Names workflow input values that need a module which is missing or off in the install mode."""
    inputs = workflow.data.get("inputs", {})
    for name, value in _values(config, workflow, given or {}).items():
        module = _rule(inputs[name]).get("needs", {}).get(value)
        if module and not config.active(module):
            yield msg("input_needs_module", name, value, workflow.id, module)


def input_expects(config: Config, workflow: Owner, given: Mapping[str, Any]) -> Iterator[str]:
    """Names inputs that do not fit the value of another input."""
    inputs, values = workflow.data.get("inputs", {}), _values(config, workflow, given)
    for name, value in values.items():
        for other, pattern in _rule(inputs[name]).get("expects", {}).get(value, {}).items():
            if not re.search(pattern, str(values.get(other) or "")):
                yield msg("input_expected", f"--{other}", pattern, name, value)
