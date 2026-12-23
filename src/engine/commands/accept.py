"""ah workflow accept: answers a step waiting for a human."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run import answer
from ..run.service import Service, reply


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    changes = invocation.text("changes")
    return answer.told(service.lead(service.find(invocation.text("id")), lambda live: reply(live, changes, "shell")))
