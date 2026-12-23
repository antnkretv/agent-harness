"""ah workflow skip: skips a step or a whole stage of a blocked run."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run.human import obey
from ..run.service import Service


def run(invocation: Invocation) -> int:
    return obey(Service(current.valid(), warn), "skip", invocation.values, "shell")
