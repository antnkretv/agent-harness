"""Programs of the bridge and of the declared language servers are installed."""

from collections.abc import Iterator

from core.api import Finding, process

from ..bridge.serve import BRIDGE, declared
from ..messages import msg


def check() -> Iterator[Finding]:
    """Names programs that are not found."""
    if process.missing(BRIDGE):
        yield {"ruleId": "tools.lsp/programs", "message": {"text": msg("lsp_bridge_missing", BRIDGE)}}
    for name, server in declared().items():
        if missing := process.missing(server["run"]):
            yield {"ruleId": "tools.lsp/programs", "message": {"text": f"{name}: {msg('lsp_server_missing', missing)}"}}
