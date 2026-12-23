"""ah workflow skip: skips a step or a whole stage of a blocked run; the release cannot do it yet."""

from core.cli.usage import Invocation

from ..run.launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
