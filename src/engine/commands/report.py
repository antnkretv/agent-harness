"""ah workflow report: accepts an agent report and advances the workflow."""

from core.cli.usage import Invocation

from ..run.launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
