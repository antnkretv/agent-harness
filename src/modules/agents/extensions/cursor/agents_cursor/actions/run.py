"""agents.run: runs the CLI of Cursor without a window."""

import json
import os
import shlex
import tempfile
from collections.abc import Container
from pathlib import Path
from typing import Any

from core.api import ActionResult, config, process
from engine.api import context
from engine.api.types import RunIn, RunOut, Usage

from ..messages import msg
from .permissions import directory, settings

_TAIL = 2000
"""Characters of the output that tell why the program has ended without a result."""


def run(i: RunIn) -> ActionResult[RunOut]:
    given, workdir = config.settings("agents.cursor"), context.current()["workdir"]
    command = ["cursor-agent", "-p", "--output-format", "stream-json", "--workspace", workdir, "--trust", "--disable-project-configs",
               *(["--model", given["model"]] if given.get("model") else []), *(["--approve-mcps"] if i["servers"] else [])]
    servers = {name: {"command": "ah", "args": ["tools", "mcp", "serve", name]} for name in i["servers"]}
    files = {"cli-config.json": settings(given["permissions"][i["role"]]["allow"], [], i["servers"]),
             "mcp.json": json.dumps({"mcpServers": servers})}
    env = _environment()
    if given.get("apiKey"):
        env["CURSOR_API_KEY"] = given["apiKey"]
    with tempfile.TemporaryDirectory(prefix=".ah-", dir=Path.home()) as place:
        home, prompt = Path(place) / "home", Path(place) / "prompt.md"
        _link(Path.home(), home, [".cursor"])
        for source in dict.fromkeys([Path.home() / ".cursor", directory()]):   # хуки комплекта лежат в первом
            _link(source, home / ".cursor", files)
        for name, text in files.items():
            (home / ".cursor" / name).write_text(text, encoding="utf-8")
        env |= {"HOME": str(home), "CURSOR_CONFIG_DIR": str(home / ".cursor")}
        prompt.write_text(i["prompt"], encoding="utf-8")
        done = process.run(f"{shlex.join(command)} < {shlex.quote(str(prompt))}", cwd=workdir, env=env)
    return _outcome(done["exitCode"], done["output"])


def _environment() -> dict[str, str]:
    """Returns the environment without the secrets of git extensions."""
    secrets = {setting.get("env") for declared in config.extensions("git").values()
               for setting in declared.get("settings", {}).values() if setting.get("secret")}
    return {name: value for name, value in os.environ.items() if name not in secrets}


# Права и серверы CLI читает только из домашнего каталога, а файлы человека менять нельзя, поэтому каталог у запуска свой. Лежит
# он не во временном каталоге: туда любая роль пишет отчет, а ссылки ведут к файлам человека.
def _link(source: Path, target: Path, own: Container[str]) -> None:
    """Makes a directory with links to everything in another one but its own files and what it already has."""
    target.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir() if source.is_dir() else ():
        if entry.name not in own and not (target / entry.name).is_symlink():
            (target / entry.name).symlink_to(entry)


def _outcome(code: int, output: str) -> ActionResult[RunOut]:
    result = _result(output)
    if code or result is None or result.get("is_error") or result.get("subtype") != "success":
        return {"status": "error", "cause": msg("cursor_failed", code, (result or {}).get("result") or output.strip()[-_TAIL:])}
    out: RunOut = {"exitCode": 0, "session": result["session_id"]}
    spent = result.get("usage")
    if not spent:
        return {"status": "success", "data": out}
    usage: Usage = {"inputTokens": spent["inputTokens"], "outputTokens": spent["outputTokens"],
                    "cacheTokens": spent.get("cacheReadTokens", 0) + spent.get("cacheWriteTokens", 0)}
    out["usage"] = usage
    return {"status": "success", "data": out, "events": [{"type": "agents/usage", "data": dict(usage)}]}


# splitlines здесь не годится: внутри строки JSON бывает U+2028.
def _result(output: str) -> dict[str, Any] | None:
    """Returns the last event of the stream that tells the result."""
    for line in reversed(output.split("\n")):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return None
