"""ah install: puts the release of lock.json into the cache; the launcher runs this command itself."""

from pathlib import Path

from ..config.project import find
from ..install import release
from ..messages import msg
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    target, checksum = release.pinned(find(Path.cwd()))
    release.install(target.name, checksum)
    print(msg("release_installed", target.name))
    return 0
