"""ah workflow next: executes steps up to pending and prints the current agent task."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run import answer
from ..run.live import Live
from ..run.service import Service, renew


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    blocked = []

    def seen(live: Live) -> None:
        blocked.append(live.run.blocked is not None)
        renew(live, "next")

    live = service.lead(service.find(invocation.text("id")), seen)
    return answer.told(live, was_blocked=blocked[0])
