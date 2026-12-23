"""ah workflow cancel: cancels the run."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run import answer
from ..run.service import Service, cancel


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    name = service.find(invocation.text("id"))
    service.lead(name, lambda live: cancel(live, invocation.text("reason"), "shell"), move=False)
    answer.name(name)
    return 0
