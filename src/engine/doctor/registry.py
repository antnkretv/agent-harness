"""Registry matches the files."""

from collections.abc import Iterator

from core.api.types import Finding
from core.checks.shared import finding
from core.config.effective import Config

from ..context import rules


def check(config: Config) -> Iterator[Finding]:
    """Compares the registry of project rules with the files."""
    yield from (finding("engine/registry", text, path=path) for path, text in rules.drift(config))
