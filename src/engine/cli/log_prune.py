"""ah workflow log prune: deletes finished runs; the release cannot do it yet."""

from core.cli.console.usage import Invocation

from ..launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    invocation.number("skip", 0)
    refuse_without_runner()
