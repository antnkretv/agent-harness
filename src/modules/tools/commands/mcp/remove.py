"""ah tools mcp remove: removes a server from the agent config."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("mcp-remove", cli.parse(command)))
