"""ah tools mcp serve: proxies a server over stdio."""

from core.api import cli


def run(command: cli.Command) -> int:
    return cli.finish(cli.invoke("mcp-serve", cli.parse(command)))
