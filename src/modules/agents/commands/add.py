"""ah agents add: adds an agent extension to the local config and lays out its files."""

from core.api import cli, config


def run(command: cli.Command) -> int:
    config.add_extension("agents", cli.parse(command)["name"])
    return cli.sync()
