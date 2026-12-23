"""ah workflow log prune: deletes finished runs."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...journal.prune import prune
from ...journal.state import directory, opened
from ...messages import msg


def run(invocation: Invocation) -> int:
    keep = invocation.number("skip", 0) or 0
    done = prune(opened(directory(current.project()), warn), keep=keep)
    print(msg("runs_deleted", done.deleted, done.kept, done.freed))
    for name in done.unfinished:
        print(msg("run_unfinished", name, name))
    return 0
