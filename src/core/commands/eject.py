"""ah eject: copies a prompt or a template of the kit into .ah/."""

from ..cli.output import print_copied
from ..cli.usage import Invocation
from ..config import current
from ..install.eject import eject


def run(invocation: Invocation) -> int:
    config = current.valid()
    print_copied(config, eject(config, invocation.text("kind") or "", invocation.text("id") or ""))
    return 0
