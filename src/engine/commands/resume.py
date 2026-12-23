"""ah workflow resume: resumes a blocked run."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..run import answer
from ..run.live import Live
from ..run.service import Service, resume


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)

    def act(live: Live) -> None:
        resume(live, "shell")
        answer.name(live.run.id)

    return answer.told(service.lead(service.find(invocation.text("id")), act))
