"""Commands ah git."""

from core.api import cli, process


def handoff(command: cli.Command) -> int:
    """Hands off the task copy, the current branch by default."""
    given = cli.parse(command)
    if "branch" not in given:
        current = process.run(["git", "symbolic-ref", "--short", "HEAD"])
        if current["exitCode"] == 0:
            given["branch"] = current["output"]["tail"].strip()
    return cli.finish(cli.invoke("handoff", given))


def take(command: cli.Command) -> int:
    """Takes a task copy."""
    return cli.finish(cli.invoke("take", cli.parse(command)))
