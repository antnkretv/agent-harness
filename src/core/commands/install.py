"""ah install: puts the release of lock.json and the programs of its extensions into the cache."""

# Команду исполняет сам лаунчер.

from pathlib import Path

from ..cli.usage import Invocation
from ..config.effective import Config
from ..config.project import find
from ..install import programs, release
from ..messages import msg
from ..registry.declarations import Registry, Release


def run(invocation: Invocation) -> int:
    project = find(Path.cwd())
    target, checksum = release.pinned(project)
    release.install(target.name, checksum)
    assert project is not None
    # Лаунчер может быть другой версии: объявления берутся из закрепленного выпуска.
    programs.install(Config(project, Registry(Release(target), project.ah)).require_valid())
    print(msg("release_installed", target.name))
    return 0
