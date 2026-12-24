"""ah workflow run: starts a run or continues the unfinished one of the task."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..cli.answer import name, show
from ..journal import machine
from ..run import answer
from ..run.flags import merged
from ..run.live import Live
from ..run.service import Service, renew


def run(invocation: Invocation) -> int:
    config, workflow = current.valid(), invocation.text("workflow") or ""
    service = Service(config, warn)
    skip = invocation.text("skip")
    call, spent = merged(config, workflow, dict(invocation.free), invocation.text("stage"), None if skip is None else skip.split(","))
    target, started = service.begin(workflow, call)

    def act(live: Live) -> None:
        if not started:
            renew(live, "run", call)
        if spent:
            machine.spend(str(config.project.workdir), workflow, spent)
        machine.call(target, "run", started)
        name(target)

    return show(answer.of(service.lead(target, act)))
