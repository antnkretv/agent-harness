"""Copies of built-in workflows in the project."""

from pathlib import Path

from core.config.effective import Config
from core.install.eject import copy_of

from .places import workflow_named


def eject(config: Config, name: str) -> Path:
    """Copies a workflow of the release into .ah/ and returns the copy."""
    workflow = workflow_named(config.registry.built_in, name)
    own = config.owners[workflow.id].dir   # копию в папке другого написания повторить нельзя
    target = config.project.ah / "workflows" / workflow.id if own == workflow.dir else own
    return copy_of(config, "workflow", workflow.dir, target)
