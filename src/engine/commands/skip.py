"""ah workflow skip: skips a step or a whole stage of a blocked run."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run import answer
from ..run.live import Live
from ..run.service import Service, skip


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    target, reason = invocation.text("stage") or "", invocation.text("reason") or ""

    def act(live: Live) -> None:
        skip(live, target, reason, "shell")
        answer.name(live.run.id)

    return answer.told(service.lead(service.find(invocation.text("id")), act))
