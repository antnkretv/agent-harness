"""Commands ah git."""

from core.api import cli


def handoff(command: cli.Command) -> int:
    """Hands off the task copy."""
    return cli.finish(cli.invoke("handoff", cli.parse(command)))


def take(command: cli.Command) -> int:
    """Takes a task copy."""
    return cli.finish(cli.invoke("take", cli.parse(command)))
