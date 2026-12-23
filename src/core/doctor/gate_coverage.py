"""Every gate covers some files."""

from collections.abc import Iterator

from ..api.types import Finding
from ..checks.shared import enabled_gates, finding
from ..config.effective import Config
from ..context import git
from ..context.masks import matching
from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Names gates whose globs match no file."""
    files = git.files(config.project.workdir)
    for gate in enabled_gates(config):
        if gate.paths is not None and not matching(files, gate.paths):
            yield finding("core/gate-coverage", msg("gate_no_files", gate.id, ", ".join(gate.paths)))
