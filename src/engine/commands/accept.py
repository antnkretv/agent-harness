"""ah workflow accept: answers a step waiting for a human; the release cannot do it yet."""

from core.cli.usage import Invocation

from ..run.launch import refuse_without_runner


def run(invocation: Invocation) -> int:
    refuse_without_runner()
