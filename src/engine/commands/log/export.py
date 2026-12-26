"""ah workflow log export: packs runs into an archive."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current
from core.lib.refusal import INVALID, Refusal

from ...journal.export import pack
from ...journal.remote import everywhere
from ...messages import msg


def run(invocation: Invocation) -> int:
    config = current.valid()
    with everywhere(config, invocation.text("id"), invocation.number("take", 1) or 1, warn) as runs:
        if not runs:
            raise Refusal(INVALID, msg("journal_empty"))
        archive = pack(config.project, runs, warn)
    print(archive.relative_to(config.project.root).as_posix())
    return 0
