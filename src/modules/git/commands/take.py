"""ah git take: takes a task copy."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("take", cli.parse(command)))
