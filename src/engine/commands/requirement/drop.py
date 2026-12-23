"""ah workflow requirement drop: drops a requirement with a reason; the release cannot do it yet."""

from core.cli.usage import Invocation

from ...run.launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
