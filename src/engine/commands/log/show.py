"""ah workflow log show: prints journal records as they are."""

import sys

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...journal.records import lines, made
from ...journal.remote import everywhere


def run(invocation: Invocation) -> int:
    with everywhere(current.valid(), invocation.text("id"), invocation.number("take", 1) or 1, warn) as runs:
        for _, printed in made(runs, lambda recorded: list(lines(recorded)), warn):
            sys.stdout.writelines(f"{line}\n" for line in printed)
    return 0
