"""agents.run: runs Codex without a window."""

import json
import os
import shlex
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from core.api import ActionResult, config, process
from engine.api import context
from engine.api.types import RunIn, RunOut, Usage

from ..messages import msg
from .permissions import permissions
from .transcript import usage

_TAIL = 2000
"""Characters of the output that tell why the program has ended without a result."""


# Новые хуки пользователя Codex без подтверждения человека не исполняет, а в CI подтвердить их некому.
def run(i: RunIn) -> ActionResult[RunOut]:
    settings, workdir = config.settings("agents.codex"), context.current()["workdir"]
    rights = permissions({"role": i["role"], "allow": settings["permissions"][i["role"]]["allow"]})
    if rights["status"] != "success":
        return {"status": "error", "cause": msg("codex_failed", "-", rights["status"])}
    command = ["codex", "exec", "--json", "--ignore-user-config", "--skip-git-repo-check", "--dangerously-bypass-hook-trust",
               "--cd", workdir, *(["--model", settings["model"]] if settings.get("model") else []), *rights["data"]["args"]]
    for name in i["servers"]:
        server = f'{{command="ah",args={json.dumps(["tools", "mcp", "serve", name])},default_tools_approval_mode="approve"}}'
        command += ["-c", f"mcp_servers.{name}={server}"]
    env = _environment()
    if settings.get("apiKey"):
        env["CODEX_API_KEY"] = settings["apiKey"]
    files = {Path(path): text for path, text in rights["data"]["files"].items()}
    with tempfile.TemporaryDirectory(prefix="ah-") as directory:
        prompt = Path(directory) / "prompt.md"
        prompt.write_text(i["prompt"], encoding="utf-8")
        try:
            for path, text in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            done = process.run(f"{shlex.join([*command, '-'])} < {shlex.quote(str(prompt))}", cwd=workdir, env=env)
        finally:
            for path in files:
                path.unlink(missing_ok=True)
    return _outcome(done["exitCode"], done["output"])


def _environment() -> dict[str, str]:
    """Returns the environment without the secrets of git extensions."""
    secrets = {setting.get("env") for declared in config.extensions("git").values()
               for setting in declared.get("settings", {}).values() if setting.get("secret")}
    return {name: value for name, value in os.environ.items() if name not in secrets}


def _outcome(code: int, output: str) -> ActionResult[RunOut]:
    session, spent, failure = None, None, None
    for event in _events(output):
        match event.get("type"):
            case "thread.started":
                session = event["thread_id"]
            case "turn.completed":
                spent = usage(event["usage"])
            case "turn.failed":
                failure = event["error"]["message"]
            case "error":   # не конец: так Codex сообщает и о повторном соединении
                failure = failure or event.get("message")
    if code or session is None or spent is None:
        return {"status": "error", "cause": msg("codex_failed", code, failure or output.strip()[-_TAIL:])}
    told: Usage = spent
    return {"status": "success", "data": {"exitCode": 0, "session": session, "usage": told},
            "events": [{"type": "agents/usage", "data": dict(told)}]}


def _events(output: str) -> Iterator[dict[str, Any]]:
    """Returns the events of the stream among other lines."""
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event
