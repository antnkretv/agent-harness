"""Commands of enabled gates are in PATH or in the tools/ cache."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..config.programs import absent, missing
from ..messages import msg
from .shared import finding, gate_commands


def check(config: Config) -> Iterator[Finding]:
    """Names programs of gate commands that are not found."""
    for gate, owner, command, directory in gate_commands(config):
        if program := missing(config, owner, command, directory):
            where = f"gate {gate.id}"
            if absent(config, owner, command):
                yield finding("core/gate-tools", msg("program_not_cached", where, program), fix="ah install")
            else:
                yield finding("core/gate-tools", msg("program_missing", where, program))
