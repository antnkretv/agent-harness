"""Workflow input values do not need modules that are missing or off in the install mode."""

from collections.abc import Iterator

from core.api.types import Finding
from core.config.effective import Config
from core.install.checks import finding

from ..definition.inputs import input_needs
from ..definition.places import workflows


def check(config: Config) -> Iterator[Finding]:
    """Checks the configured inputs of every workflow."""
    for workflow in workflows({owner.id: owner for owner in config.sound_owners()}).values():
        yield from (finding("engine/input-needs", text) for text in input_needs(config, workflow))
