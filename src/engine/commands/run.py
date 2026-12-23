"""ah workflow run: starts a run or continues the unfinished one of the task."""

from core.cli.output import warn
from core.cli.usage import Invocation
from core.config import current

from ..api.types import InputsSource
from ..run import answer
from ..run.live import Live
from ..run.service import Call, Service, renew


def run(invocation: Invocation) -> int:
    service = Service(current.valid(), warn)
    flags: dict[str, object] = dict(invocation.free)
    if issue := invocation.text("issue"):
        flags["issue"] = issue
    named = invocation.text("skip")
    stage, skip = invocation.text("stage"), None if named is None else named.split(",")
    sources: dict[str, InputsSource] = dict.fromkeys((*flags, "stage", "skip"), "shell")
    call = Call(flags, sources, stage=stage, skip=skip)
    name, started = service.begin(invocation.text("workflow") or "", call)

    def act(live: Live) -> None:
        if not started:
            renew(live, "run", call)
        answer.name(name)

    return answer.told(service.lead(name, act))
