"""ah workflow eject: copies a workflow of the release into .ah/."""

from core.cli.console.output import print_copied
from core.cli.console.usage import Invocation
from core.config import current

from ..eject import eject


def run(invocation: Invocation) -> int:
    config = current.valid()
    print_copied(config, eject(config, invocation.text("workflow") or ""))
    return 0
