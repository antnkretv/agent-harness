"""ah workflow log prune: deletes finished runs."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...journal.prune import told


def run(invocation: Invocation) -> int:
    told(current.project(), invocation.number("skip", 0) or 0, warn)
    return 0
