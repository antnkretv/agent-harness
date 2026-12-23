"""ah workflow resume: resumes a blocked run."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run.human import obey
from ..run.service import Service


def run(invocation: Invocation) -> int:
    return obey(Service(current.valid(), warn), "resume", invocation.values, "shell")
