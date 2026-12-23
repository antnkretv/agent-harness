"""ah agents hook: handles an agent hook."""

from core.api import cli


def run(command: cli.Command) -> int:
    # Правила хуков исполняет диспетчер движка, задача #280; до него ответа агенту нет и в запуске.
    cli.parse(command)
    return 0
