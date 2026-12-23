"""ah eject: copies a prompt or a template of the kit into .ah/."""

from ..config import current
from ..install.eject import eject
from .console.output import print_copied
from .console.usage import Invocation


def run(invocation: Invocation) -> int:
    config = current.valid()
    print_copied(config, eject(config, invocation.text("kind") or "", invocation.text("id") or ""))
    return 0
