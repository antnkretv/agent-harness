"""Commands ah agents."""

from core.api import cli, config


# Правила хуков исполняет диспетчер движка, задача #280; до него ответа агенту нет и в запуске.
def hook(command: cli.Command) -> int:
    """Handles an agent hook."""
    cli.parse(command)
    return 0


def add(command: cli.Command) -> int:
    """Adds an agent extension to the local config and lays out its files."""
    config.add_extension("agents", cli.parse(command)["name"])
    return cli.sync()
