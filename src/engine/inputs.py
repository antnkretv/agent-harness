"""Checks of workflow inputs shared by doctor checks and commands."""

import re
from collections.abc import Iterator, Mapping
from typing import Any, Literal

from core.config.effective import Config
from core.registry.declarations import Owner
from core.registry.typecheck import problem

from .messages import msg


def input_problem(inputs: Mapping[str, Any], name: str, value: object, shown: str) -> str | None:
    """Checks a value of an input of a workflow or a stage; shown is what a person calls the input."""
    spec = inputs.get(name)
    if spec is None:
        return msg("input_unknown", shown)
    rule = spec if isinstance(spec, dict) else {}
    if "enum" in rule:
        return problem(value, Literal[tuple(rule["enum"])], shown)
    fits = "pattern" not in rule or isinstance(value, str) and re.search(rule["pattern"], value)
    return None if fits else msg("input_pattern", shown, rule["pattern"])


def input_needs(config: Config, workflow: Owner, given: Mapping[str, Any] | None = None) -> Iterator[str]:
    """Names workflow input values that need a module which is missing or off in the install mode."""
    configured = config.values.at(("workflows", workflow.id, "inputs")) or {}
    for name, spec in workflow.data.get("inputs", {}).items():
        if isinstance(spec, dict):
            value = {**configured, **(given or {})}.get(name, spec.get("default"))
            module = spec.get("needs", {}).get(value)
            if module and not config.active(module):
                yield msg("input_needs_module", name, value, workflow.id, module)
