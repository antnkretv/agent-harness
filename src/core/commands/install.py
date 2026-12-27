"""ah install: puts programs of enabled extensions into the cache."""

# Сам выпуск до этого ставит лаунчер.

from ..cli.usage import Invocation
from ..config import current
from ..install import programs
from ..messages import msg
from ..registry.declarations import running


def run(invocation: Invocation) -> int:
    programs.install(current.valid())
    print(msg("release_installed", running().dir.name))
    return 0
