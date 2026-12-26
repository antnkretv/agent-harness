"""Bridge from an agent to the declared language servers."""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.api import call_each, config, data, process
from modules.tools.types import LspServer, Server

from .messages import msg

_BRIDGE = "lsp-mcp-server"
_PATCH = Path(__file__).with_name("patch.mjs")
# Без корня приложения сервер от корня репозитория видит только первое решение .NET и не находит TypeScript приложения.
_ROOTS: Mapping[str, list[str]] = {
    "csharp-ls": ["*.sln", "*.slnx", "*.csproj"],
    "typescript-language-server": ["tsconfig.json", "jsconfig.json", "package.json"],
}


# core.api.process ждет конца команды и не отдает ей stdin агента, поэтому мост запущен без него.
def run() -> None:
    """Runs lsp-mcp-server until the agent leaves."""
    if process.missing(_BRIDGE):
        sys.exit(msg("lsp_bridge_missing", _BRIDGE))
    signal.signal(signal.SIGTERM, lambda number, frame: sys.exit())
    env = _environment()
    settings = {"servers": _servers(), "requestTimeout": 180000, "minify": "full"}
    with tempfile.TemporaryDirectory(prefix="ah-lsp-") as place:
        # Свой конфиг программа ищет только в текущем каталоге и в домашнем.
        Path(place, ".lsp-mcp.json").write_text(json.dumps(settings), encoding="utf-8")
        program = shutil.which(_BRIDGE, path=env["PATH"]) or _BRIDGE
        sys.exit(subprocess.run([program], cwd=place, env=env, check=False).returncode)


def _environment() -> dict[str, str]:
    """Returns the environment of the bridge and of the language servers."""
    # Закрепленные программы ядро ставит в PATH только своим командам.
    path = process.run([sys.executable, "-c", "import os; print(os.environ['PATH'], end='')"])["output"]
    options = f"--import={_PATCH.as_uri()} {os.environ.get('NODE_OPTIONS', '')}".strip()
    env = {**os.environ, "PATH": path, "NODE_OPTIONS": options, "LSP_WORKSPACE_ROOT": os.getcwd()}
    # csharp-ls не ищет .NET по PATH.
    if dotnet := shutil.which("dotnet", path=path):
        env.setdefault("DOTNET_ROOT", str(Path(dotnet).resolve().parent))
    return env


def _servers() -> list[dict[str, Any]]:
    """Returns language servers in the form of lsp-mcp-server."""
    found = []
    for name, server in _declared().items():
        if reason := _refusal(server):
            print(msg("lsp_server_left_out", name, reason), file=sys.stderr)
            continue
        shell = ["cmd", "/d", "/s", "/c"] if sys.platform == "win32" else ["sh", "-c"]
        found.append({"id": name, "extensions": _extensions(server["paths"]), "languageIds": [],
                      "command": shell[0], "args": [*shell[1:], server["run"]], "rootPatterns": _ROOTS.get(name, [])})
    return found


# Негодную запись называет ah doctor.
def _declared() -> dict[str, LspServer]:
    """Returns language servers of the config and of all modules by name."""
    found: dict[str, Server] = dict(config.settings("tools"))
    for result in call_each("servers", {}).values():
        if result["status"] == "success":
            for name, server in result["data"].items():
                if not data.problem(server, Server, name):
                    found.setdefault(name, server)
    return {name: server for name, server in found.items() if server["kind"] == "lsp"}


def _refusal(server: LspServer) -> str | None:
    """Returns why a language server cannot be served."""
    if server.get("roles"):
        return msg("lsp_server_roles")
    if unset := next((name for name in server.get("env", []) if not os.environ.get(name)), None):
        return msg("lsp_server_no_env", unset)
    if not _extensions(server["paths"]):
        return msg("lsp_server_no_extension")
    if missing := process.missing(server["run"]):
        return msg("lsp_server_missing", missing)
    return None


# Программа выбирает сервер только по расширению файла.
def _extensions(masks: list[str]) -> list[str]:
    """Returns file extensions of path masks."""
    ends = [end for mask in masks for end in re.findall(r"\.(\w+|\{[\w,]+\})$", mask)]
    return list(dict.fromkeys(f".{name}" for end in ends for name in end.strip("{}").split(",")))
