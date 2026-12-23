"""ah workflow next: executes steps up to pending and prints the current agent task; the release cannot do it yet."""

from core.cli.usage import Invocation

from ..run.launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
