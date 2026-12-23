"""ah upgrade: moves the project to the running release, then does what ah sync does."""

from ..config import current
from ..install import sync
from ..messages import msg
from .console.output import print_findings, warn
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    version, diffs = sync.upgrade(current.valid())
    for line in (msg("release_pinned", version), *diffs):
        print(line)
    return print_findings(sync.sync(current.valid(), warn))
