"""Commands of enabled gates are in PATH or in the tools/ cache."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config import machine
from ..config.effective import Config
from ..gates import gates
from ..install.checks import enabled_gates, finding
from ..lib.process import missing
from ..messages import msg


def check(config: Config) -> Iterator[Finding]:
    """Names programs of gate commands that are not found."""
    for gate in enabled_gates(config):
        for command, directory in [] if gate.is_python else gates.commands(config, gate):
            if program := missing(command, directory, machine.tools()):
                yield finding("core/gate-tools", msg("program_missing", f"gate {gate.id}", program))
