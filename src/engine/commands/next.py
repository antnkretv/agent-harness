"""ah workflow next: executes steps up to pending and prints the current agent task."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..cli.answer import show
from ..run import answer
from ..run.service import Service, renew


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    return show(answer.of(service.lead(service.find(invocation.text("id")), lambda live: renew(live, "next"))))
