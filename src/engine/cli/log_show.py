"""ah workflow log show: prints journal records as they are; the release cannot do it yet."""

from core.cli.console.usage import Invocation

from ..launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    invocation.number("take", 1)
    refuse_without_runner()
