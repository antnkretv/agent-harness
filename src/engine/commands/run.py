"""ah workflow run: starts a run or continues the unfinished one of the task."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current
from core.lib.refusal import INVALID, Refusal

from ..cli.answer import name, show
from ..definition.inputs import short_flags
from ..definition.places import workflow_named
from ..journal import machine
from ..messages import msg
from ..run import answer
from ..run.flags import merged
from ..run.live import Live
from ..run.service import Service, renew


def run(invocation: Invocation) -> int:
    config = current.valid()
    owner = workflow_named(config.owners, invocation.text("workflow") or "")
    workflow, letters = owner.id, short_flags(owner.data.get("inputs", {}))
    service = Service(config, warn)
    given = [(letters.get(name, name), value) for name, value in invocation.free]
    skip, flags, names = invocation.text("skip"), dict(given), [name for name, _ in given]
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
