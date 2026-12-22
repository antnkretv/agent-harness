"""Commands ah tools."""

from core.api import cli


def mcp_add(command: cli.Command) -> int:
    """Adds a server to the agent config."""
    return cli.finish(cli.invoke("mcp-add", cli.parse(command)))


def mcp_remove(command: cli.Command) -> int:
    """Removes a server from the agent config."""
    return cli.finish(cli.invoke("mcp-remove", cli.parse(command)))


def mcp_list(command: cli.Command) -> int:
    """Lists servers."""
    return cli.finish(cli.invoke("mcp-list", cli.parse(command)))


def mcp_serve(command: cli.Command) -> int:
    """Proxies a server over stdio."""
    return cli.finish(cli.invoke("mcp-serve", cli.parse(command)))
