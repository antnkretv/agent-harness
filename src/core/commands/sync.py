"""ah sync: brings files outside .ah/ in line with the config."""

from ..cli.output import print_findings, warn
from ..cli.usage import Invocation
from ..config import current
from ..install.sync import sync


def run(invocation: Invocation) -> int:
    return print_findings(sync(current.valid(), warn, remove=invocation.flag("remove")))
