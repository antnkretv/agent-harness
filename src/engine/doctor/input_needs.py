"""Workflow input values do not need modules that are missing or off in the install mode."""

from collections.abc import Iterator

from core.api.types import Finding
from core.config.effective import Config
from core.install.checks import finding

from ..inputs import input_needs


def check(config: Config) -> Iterator[Finding]:
    """Checks the configured inputs of every workflow."""
    for workflow in config.sound_owners():
        yield from (finding("engine/input-needs", text) for text in input_needs(config, workflow))
