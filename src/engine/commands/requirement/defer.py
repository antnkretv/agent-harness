"""ah workflow requirement defer: defers a requirement to the next PR."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ...run import answer
from ...run.service import Service, decide


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    number, reason = invocation.number("number", 1) or 0, invocation.text("reason") or ""
    return answer.told(service.lead(service.find(invocation.text("id")), lambda live: decide(live, number, "deferred", reason)))
