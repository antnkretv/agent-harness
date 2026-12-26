"""ah agents hook: handles an agent hook."""

from core.api import cli


def run(command: cli.Command) -> int:
    raise NotImplementedError
