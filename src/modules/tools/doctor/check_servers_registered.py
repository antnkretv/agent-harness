"""MCP servers of ah tools are registered with the agent."""

from core.api import Finding


def check() -> list[Finding]:
    raise NotImplementedError
