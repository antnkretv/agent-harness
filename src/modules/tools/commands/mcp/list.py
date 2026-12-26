"""ah tools mcp list: lists servers."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("mcp-list", cli.parse(command)))
