"""ah tools mcp add: adds a server to the agent config."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("mcp-add", cli.parse(command)))
