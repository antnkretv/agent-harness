"""ah workflow run: starts a run or continues the unfinished one of the task."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current
from core.lib.refusal import INVALID, Refusal

from ..cli.answer import name, show
from ..journal import machine
from ..messages import msg
from ..run import answer
from ..run.flags import merged
from ..run.live import Live
from ..run.service import Service, renew


def run(invocation: Invocation) -> int:
    config, workflow = current.valid(), invocation.text("workflow") or ""
    service = Service(config, warn)
    skip, flags = invocation.text("skip"), dict(invocation.free)
    names = [flag for flag, _ in invocation.free]
    if twice := next((flag for flag in flags if names.count(flag) > 1), None):
        raise Refusal(INVALID, msg("input_twice", twice))
    call, spent = merged(config, workflow, flags, invocation.text("stage"), None if skip is None else skip.split(","))
    target, started = service.begin(workflow, call)

    def act(live: Live) -> None:
        if not started:
            renew(live, "run", call)
        if spent:
            machine.spend(str(config.project.workdir), workflow, spent)
        machine.call(target, "run", started)
        name(target)

    return show(answer.of(service.lead(target, act)))
