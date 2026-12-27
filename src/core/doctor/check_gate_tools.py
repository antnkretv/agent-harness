"""Commands of enabled gates are in PATH or in the tools/ cache."""

from collections.abc import Iterator

from ..api.types import Finding
from ..config.effective import Config
from ..config.programs import environment, pinned
from ..gates import gates
from ..lib.process import missing
from ..messages import msg
from .shared import enabled_gates, finding


def check(config: Config) -> Iterator[Finding]:
    """Names programs of gate commands that are not found."""
    path = environment(config)["PATH"]
    declared = {program.name for program in pinned(config)}
    for gate in enabled_gates(config):
        for command, directory in [] if gate.is_python else gates.commands(config, gate):
            if program := missing(command, directory, path):
                yield finding("core/gate-tools", msg("program_missing", f"gate {gate.id}", program),
                              fix="ah install" if program in declared else None)
