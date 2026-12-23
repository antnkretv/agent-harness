"""ah workflow requirement defer: defers a requirement to the next PR."""

from core.cli.usage import Invocation

from ...run.launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
