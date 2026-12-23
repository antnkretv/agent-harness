"""ah cicd ci: runs a triggers row."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("ci", {"line": cli.parse(command)["row"]}))
