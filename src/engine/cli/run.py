"""ah workflow run: checks what the run needs; the release cannot run its steps yet."""

from core.cli.console.usage import Invocation
from core.config import current

from ..launch import check, refuse_without_runner
from ..places import workflow_named


def run(invocation: Invocation) -> int:
    config = current.valid()
    workflow = workflow_named(config.owners, invocation.text("workflow") or "")
    flags = dict(invocation.free)
    if issue := invocation.text("issue"):
        flags["issue"] = issue
    skip = invocation.text("skip")
    check(config, workflow, flags, stage=invocation.text("stage"), skip=[] if skip is None else skip.split(","))
    refuse_without_runner()
