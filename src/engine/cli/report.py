"""ah workflow report: accepts an agent report and advances the workflow; the release cannot do it yet."""

from core.cli.console.usage import Invocation

from ..launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
