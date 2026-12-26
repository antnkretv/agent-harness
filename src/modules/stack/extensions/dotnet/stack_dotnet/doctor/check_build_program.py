"""The program of the build is on the machine."""

from collections.abc import Iterator

from core.api import Finding, gates, process

from ..messages import msg
from ..repo.files import apps


# core/gate-tools гейты на Python не смотрит.
def check() -> Iterator[Finding]:
    """Names programs of the setting build that are not found."""
    for app in apps() if "stack.dotnet/build" in gates.declared() else []:
        if program := process.missing(app["build"], cwd=app["dir"]):
            yield {"ruleId": "stack.dotnet/build-program", "message": {"text": msg("dotnet_program_missing", app["dir"], program)}}
