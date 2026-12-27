"""Servers of the config and of all modules."""

from collections.abc import Iterable
from pathlib import Path

from core.api import call_each, config, data
from core.api.types import ApiError

from ..messages import msg
from ..types import McpServer, Server

CONFIG = "config"
_EXTENSIONS = Path(__file__).parents[1] / "extensions"


def configured() -> dict[str, tuple[str, Server]]:
    """Returns servers of the config section with their source by name."""
    return {name: (CONFIG, server) for name, server in config.settings("tools").items()}


# Одно имя у двух владельцев: раздел конфига сильнее, дальше - порядок ответов.
def collect() -> tuple[dict[str, tuple[str, Server]], list[str]]:
    """Returns servers with their sources by name and what is wrong with the rest."""
    found, wrong = configured(), []
    for source, result in call_each("servers", {}).items():
        if result["status"] != "success":
            wrong.append(msg("server_source_failed", source, result.get("cause", result["status"])))
            continue
        for name, server in result["data"].items():
            if text := data.problem(server, Server, name):
                wrong.append(msg("server_source_failed", source, text))
            else:
                found.setdefault(name, (source, server))
    return found, wrong


def mcp(name: str) -> McpServer:
    """Returns a declared MCP server."""
    own = configured()
    found, wrong = (own, []) if name in own else collect()   # ради записи конфига остальных владельцев не спрашивают
    if name not in found:
        raise unknown(name, wrong)
    server = found[name][1]
    if server["kind"] != "mcp":
        raise ApiError(msg("server_not_mcp", name))
    return server


def unknown(name: str, wrong: Iterable[str] = ()) -> ApiError:
    """Returns the refusal of a server nobody declares, with the entry to add."""
    entry = f"use: {name}" if (_EXTENSIONS / name).is_dir() else "kind: mcp, run: <command>"
    return ApiError(msg("server_unknown", name, "".join(f"; {text}" for text in wrong), name, entry))


def allows(server: Server, role: str) -> bool:
    """Tells whether a role may use a server."""
    return role in (server.get("roles") or [role])
