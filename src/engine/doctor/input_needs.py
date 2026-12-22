"""Workflow input values do not need modules that are missing or off in the install mode."""

from collections.abc import Iterator, Mapping
from typing import Any

from core.api.types import Finding
from core.config.effective import Config
from core.install.checks import finding
from core.registry.declarations import Owner

from ..messages import msg


def input_needs(config: Config, workflow: Owner, given: Mapping[str, Any] | None = None) -> Iterator[str]:
    """Names workflow input values that need a module which is missing or off in the install mode."""
    configured = config.values.at(("workflows", workflow.id, "inputs")) or {}
    for name, spec in workflow.data.get("inputs", {}).items():
        if isinstance(spec, dict):
            value = {**configured, **(given or {})}.get(name, spec.get("default"))
            module = spec.get("needs", {}).get(value)
            if module and not config.active(module):
                yield msg("input_needs_module", name, value, workflow.id, module)


def check(config: Config) -> Iterator[Finding]:
    """Checks the configured inputs of every workflow."""
    for workflow in config.sound_owners():
        yield from (finding("engine/input-needs", text) for text in input_needs(config, workflow))
