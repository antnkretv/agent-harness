"""Sections of workflows in the config refer to existing steps, inputs, settings and prompts."""

from collections.abc import Iterator, Mapping
from typing import Any

from core.api.types import Finding
from core.config.effective import Config
from core.context import texts
from core.install.checks import finding
from core.refusal import Refusal
from core.registry.declarations import Owner
from core.registry.typecheck import problem, short

from ..messages import msg


def _section(config: Config, workflow: Owner, section: Mapping[str, Any]) -> Iterator[str]:
    key = f"workflows.{workflow.id}"
    steps = {step["id"]: step for step in workflow.data["steps"]}
    for part in ("steps", "before", "after"):
        yield from (msg("step_unknown", key, part, name) for name in section.get(part, {})
                    if name not in steps)
    for step, settings in section.get("steps", {}).items():
        for reviewer in settings.get("reviewers", []):
            name = reviewer if "/" in reviewer else f"{workflow.id}/{reviewer}"
            try:
                if not texts.find(config, "prompt", name):
                    yield msg("reviewer_no_prompt", key, step, name)
            except Refusal as refusal:
                yield str(refusal)
    declared = workflow.data.get("inputs", {})
    for name, value in section.get("inputs", {}).items():
        spec = declared.get(name)
        allowed = spec.get("enum") if isinstance(spec, dict) else None
        if spec is None:
            yield msg("input_unknown", key, name)
        elif allowed and value not in allowed:
            yield f"{key}.inputs.{name} {msg('input_value', ', '.join(allowed))}"
    for name, value in section.get("settings", {}).items():
        setting = workflow.settings.get(name)
        text = problem(value, short(setting["type"]), f"{key}.settings.{name}") if setting else \
            msg("workflow_setting_unknown", key, name)
        if text:
            yield text


def check(config: Config) -> Iterator[Finding]:
    """Checks the section of every workflow in every config layer."""
    sound = {workflow.id: workflow for workflow in config.sound_owners()}
    for layer in config.layers:
        for name, section in layer.data.get("workflows", {}).items():
            if name in sound:
                yield from (finding("engine/config", text) for text in _section(config, sound[name], section))
            elif name not in config.owners:
                yield finding("engine/config", msg("workflow_section_unknown", name))
