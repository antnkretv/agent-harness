"""ah workflow log export: packs runs into an archive."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current
from core.lib.refusal import INVALID, Refusal

from ...journal.export import pack
from ...journal.records import chosen
from ...journal.remote import of_tasks
from ...messages import msg


def run(invocation: Invocation) -> int:
    name, take = invocation.text("id"), invocation.number("take", 1) or 1
    config = current.valid()
    own = chosen(config.project, [], run=name, take=take)
    if not own:
        raise Refusal(INVALID, msg("journal_empty"))
    archive = pack(config.project, chosen(config.project, of_tasks(config, own, warn), run=name, take=take))
    print(archive.relative_to(config.project.root).as_posix())
    return 0
