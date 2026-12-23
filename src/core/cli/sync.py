"""ah sync: brings files outside .ah/ in line with the config."""

from ..config import current
from ..install.sync import sync
from .console.output import print_findings, warn
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    return print_findings(sync(current.valid(), warn, remove=invocation.flag("remove")))
