"""ah cicd check: checks the PR."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("check", cli.parse(command)))
