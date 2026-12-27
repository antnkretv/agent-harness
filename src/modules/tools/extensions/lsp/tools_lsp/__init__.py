"""Extension tools.lsp: language servers for agents through lsp-mcp-server."""

import shlex
import subprocess
import sys
from pathlib import Path

from core.api import ActionResult
from core.api.types import Empty
from modules.tools.types import Server

_CODE = Path(__file__).resolve().parent
_PLACES = [str(_CODE.parents[4]), str(_CODE.parent)]   # выпуск и каталог расширения
_START = f"import sys; sys.path[:0] = {_PLACES!r}; from tools_lsp.bridge import serve; serve.run()"


# Без exec прокси дождется конца оболочки, а не моста, и оборвет его уборку.
def servers(i: Empty) -> ActionResult[dict[str, Server]]:
    command = [sys.executable, "-P", "-c", _START]
    line = subprocess.list2cmdline(command) if sys.platform == "win32" else f"exec {shlex.join(command)}"
    return {"status": "success", "data": {"lsp": {"kind": "mcp", "run": line}}}
