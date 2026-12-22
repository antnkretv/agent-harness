"""Handlers of workflow run commands: ah workflow <command>."""

from collections.abc import Callable, Mapping

from ..config import current
from ..install.checks import input_needs, required_modules
from ..messages import msg
from ..refusal import INVALID, UNAVAILABLE, Refusal
from ..registry.declarations import running
from .usage import Invocation


def _run(invocation: Invocation) -> int:
    config = current.valid()
    workflow = config.registry.workflow(invocation.text("workflow") or "")
    for problem in (*required_modules(config), *input_needs(config, workflow, dict(invocation.free))):
        raise Refusal(INVALID, problem)
    return _no_engine(invocation)


def _no_engine(invocation: Invocation) -> int:
    raise Refusal(UNAVAILABLE, msg("engine_missing", running().dir.name))


HANDLERS: Mapping[str, Callable[[Invocation], int]] = {
    "workflow run": _run,
    **{f"workflow {name}": _no_engine for name in ("next", "report", "resume", "skip", "cancel", "accept",
                                                   "requirement defer", "requirement drop", "log")},
}
