"""The journal of the project does not take too much space."""

from collections.abc import Iterator

from core.api.types import Finding
from core.config.effective import Config
from core.install.checks import finding

from ..journal import state
from ..messages import msg

_LIMIT = 500   # МБ; журнал комплект не удаляет, поэтому о росте только советует


def check(config: Config) -> Iterator[Finding]:
    """Advises to delete finished runs."""
    size = state.opened(state.directory(config.project), lambda text: None).size() // 1_000_000
    if size > _LIMIT:
        yield finding("engine/journal-size", msg("state_large", size), severity="info", fix="ah workflow log prune")
