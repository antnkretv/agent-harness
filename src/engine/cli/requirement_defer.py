"""ah workflow requirement defer: defers a requirement to the next PR; the release cannot do it yet."""

from core.cli.console.usage import Invocation

from ..launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
