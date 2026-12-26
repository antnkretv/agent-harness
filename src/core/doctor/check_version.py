"""The release in the cache and in PATH is the one of lock.json."""

import os
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path

from ..api.types import Finding
from ..config.effective import Config
from ..config.project import read_lock
from ..install import release
from ..messages import msg
from .shared import finding

NEEDS_VALID_CONFIG = False


def check(config: Config) -> Iterator[Finding]:
    """Compares the running release with lock.json and looks for other launchers."""
    running = config.registry.release.dir
    if release.checksum(running) != read_lock(config.project, running)["sha256"]:
        yield finding("core/version", msg("release_sum_differs", running.name), fix="ah install")
    own = Path(sys.argv[0]).resolve()
    found = (shutil.which("ah", path=directory) for directory in os.get_exec_path())
    for path in dict.fromkeys(Path(item).resolve() for item in found if item):
        # sys.argv[0] запускателя Windows стоит без .exe
        if own not in (path, path.with_suffix("")):
            yield finding("core/version", msg("other_ah", path))
