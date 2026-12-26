"""ah workflow eject: copies a workflow of the release into .ah/."""

from core.cli.output import print_copied
from core.cli.usage import Invocation
from core.config import current

from ..definition.eject import eject


def run(invocation: Invocation) -> int:
    config = current.valid()
    print_copied(config, eject(config, invocation.text("workflow") or ""))
    return 0
