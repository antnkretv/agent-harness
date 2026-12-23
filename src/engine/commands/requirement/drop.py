"""ah workflow requirement drop: drops a requirement with a reason."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...run.human import obey
from ...run.service import Service


def run(invocation: Invocation) -> int:
    return obey(Service(current.valid(), warn), "requirement drop", invocation.values, "shell")
