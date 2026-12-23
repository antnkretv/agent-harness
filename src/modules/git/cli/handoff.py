"""ah git handoff: hands off the task copy, the current branch by default."""

from core.api import cli, process


def run(command: cli.Command) -> int:
    given = cli.parse(command)
    if "branch" not in given:
        current = process.run(["git", "symbolic-ref", "--short", "HEAD"])
        if current["exitCode"] == 0:
            given["branch"] = current["output"]["tail"].strip()
    return cli.finish(cli.invoke("handoff", given))
