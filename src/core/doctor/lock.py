"""lock.json exists and passes the schema."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..config.project import read_lock
from ..install.checks import finding
from ..messages import msg

NEEDS_VALID_CONFIG = False


def check(config: Config) -> Iterator[Finding]:
    """Reads lock.json and compares its schema with the one of the project config."""
    lock = read_lock(config.project, config.registry.release.dir)
    schema = config.layer("project").get("schema")
    if schema is not None and lock["schema"] != schema:
        yield finding("core/lock", msg("schema_differs", lock["schema"], schema))
