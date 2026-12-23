"""No baseline on gates or checks with the exit-code format."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..install.checks import enabled_gates, finding
from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Names gates with a baseline that have no findings to compare."""
    yield from (finding("core/baseline-format", msg("baseline_exit_code", gate.id)) for gate in enabled_gates(config)
                if gate.entry.get("baseline") and gate.spec["format"] == "exit-code")
