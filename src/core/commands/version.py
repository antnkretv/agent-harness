"""ah version: prints the versions of the launcher and of the project release."""

# Команду исполняет сам лаунчер.

from pathlib import Path

from ..cli.usage import Invocation
from ..config import machine
from ..config.project import find
from ..install import release
from ..messages import msg


def run(invocation: Invocation) -> int:
    project = find(Path.cwd())
    pinned = release.pinned(project)[0].name if project and project.lock_file.exists() else "none"
    print(msg("version_line", machine.kit()["version"], pinned))
    return 0
