"""Commands of enabled gates are in PATH or in the tools/ cache."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..config.programs import absent, missing
from ..gates import gates
from ..messages import msg
from .shared import enabled_gates, finding


def check(config: Config) -> Iterator[Finding]:
    """Names programs of gate commands that are not found."""
    for gate in enabled_gates(config):
        owner = gate.owner.id if gate.owner else None
        for command, directory in [] if gate.is_python else gates.commands(config, gate):
            if program := missing(config, owner, command, directory):
                where = f"gate {gate.id}"
                if absent(config, owner, command):
                    yield finding("core/gate-tools", msg("program_not_cached", where, program), fix="ah install")
                else:
                    yield finding("core/gate-tools", msg("program_missing", where, program))
