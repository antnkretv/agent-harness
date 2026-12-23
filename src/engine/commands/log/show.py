"""ah workflow log show: prints journal records as they are."""

import sys

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...journal.records import chosen, lines
from ...journal.remote import of_tasks


def run(invocation: Invocation) -> int:
    name, take = invocation.text("id"), invocation.number("take", 1) or 1
    config = current.valid()
    own = chosen(config.project, [], run=name, take=take)
    for recorded in chosen(config.project, of_tasks(config, own, warn), run=name, take=take):
        sys.stdout.writelines(f"{line}\n" for line in lines(recorded))
    return 0
