"""ah workflow log prune: deletes finished runs."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...journal.prune import cleaned


def run(invocation: Invocation) -> int:
    print("\n".join(cleaned(current.project(), invocation.number("skip", 0) or 0, warn)))
    return 0
