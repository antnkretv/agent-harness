"""ah version: prints the versions of the launcher, which runs this command itself, and of the project release."""

from pathlib import Path

from ..config import machine
from ..config.project import find
from ..install import release
from ..messages import msg
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    project = find(Path.cwd())
    pinned = release.pinned(project)[0].name if project and project.lock_file.exists() else "none"
    print(msg("version_line", machine.kit()["version"], pinned))
    return 0
