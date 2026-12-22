"""Commands ah cicd."""

from core.api import cli


def check(command: cli.Command) -> int:
    """Checks the PR."""
    return cli.finish(cli.invoke("check", cli.parse(command)))


def ci(command: cli.Command) -> int:
    """Runs a triggers row."""
    return cli.finish(cli.invoke("ci", {"line": cli.parse(command)["row"]}))
