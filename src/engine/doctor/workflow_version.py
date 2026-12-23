"""Copy of a built-in workflow has the version of the kit one."""

from collections.abc import Iterator

from core.api.types import Finding
from core.config.effective import Config
from core.install.checks import finding
from core.install.eject import ejected_owners
from core.lib.refusal import Refusal

from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Names both versions of a workflow the project keeps a copy of when they differ."""
    for copy, original in ejected_owners(config):
        try:
            own, kit = copy.data["version"], original.data["version"]
        except Refusal:   # негодную копию называет core/config
            continue
        if own != kit:
            yield finding("engine/workflow-version", msg("workflow_version_differs", copy.id, own, kit),
                          path=(copy.dir / "workflow.yaml").relative_to(config.project.root).as_posix())
