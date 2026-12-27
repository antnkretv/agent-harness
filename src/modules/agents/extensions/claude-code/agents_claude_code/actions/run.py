"""agents.run: runs Claude Code without a window."""

import json
import os
import shlex
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from core.api import ActionResult, config, process
from engine.api import context
from engine.api.types import RunIn, RunOut, Usage

from ..messages import msg
from .permissions import arguments

_TAIL = 2000
"""Characters of the output that tell why the program has ended without a result."""


# Настройки копии PR прав не дают, действуют только ее запреты. Настройки пользователя нужны: в них хуки комплекта.
def run(i: RunIn) -> ActionResult[RunOut]:
    settings, workdir = config.settings("agents.claude-code"), context.current()["workdir"]
    servers = {name: {"command": "ah", "args": ["tools", "mcp", "serve", name]} for name in i["servers"]}
    command = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--setting-sources", "user",
               "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
               *(["--model", settings["model"]] if settings.get("model") else []),
               *arguments(settings["permissions"][i["role"]]["allow"], _denied(Path(workdir)), i["servers"])]
    env = _environment()
    if settings.get("apiKey"):
        env["ANTHROPIC_API_KEY"] = settings["apiKey"]
    with tempfile.TemporaryDirectory(prefix="ah-") as directory:
        prompt = Path(directory) / "prompt.md"
        prompt.write_text(i["prompt"], encoding="utf-8")
        done = process.run(f"{shlex.join(command)} < {shlex.quote(str(prompt))}", cwd=workdir, env=env)
    result = _result(done["output"])
    if done["exitCode"] or result is None or result["is_error"] or result["subtype"] != "success":
        text = (result or {}).get("result") or done["output"].strip()[-_TAIL:]
        return {"status": "error", "cause": msg("claude_failed", done["exitCode"], text)}
    out: RunOut = {"exitCode": 0, "session": result["session_id"]}
    spent: Mapping[str, Any] = result.get("modelUsage", {})
    if not spent:
        return {"status": "success", "data": out}
    usage = _usage(spent, result["total_cost_usd"])
    out |= {"model": max(spent, key=lambda name: float(spent[name]["costUSD"])), "usage": usage}
    return {"status": "success", "data": out, "events": [{"type": "agents/usage", "data": dict(usage)}]}


def _denied(workdir: Path) -> list[str]:
    """Returns what the settings of the working copy deny."""
    try:
        found = json.loads((workdir / ".claude" / "settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
    except (OSError, ValueError, LookupError, TypeError):
        return []
    return [entry for entry in found if isinstance(entry, str)] if isinstance(found, list) else []


def _environment() -> dict[str, str]:
    """Returns the environment without the secrets of git extensions."""
    secrets = {setting.get("env") for declared in config.extensions("git").values()
               for setting in declared.get("settings", {}).values() if setting.get("secret")}
    return {name: value for name, value in os.environ.items() if name not in secrets}


def _result(output: str) -> dict[str, Any] | None:
    """Returns the last event of the stream that tells the result."""
    for line in reversed(output.splitlines()):
        if line.startswith("{") and '"result"' in line:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "result":
                found: dict[str, Any] = event
                return found
    return None


# Поле usage результата не считает субагентов.
def _usage(spent: Mapping[str, Any], cost: float) -> Usage:
    """Returns the usage of all models of a session."""
    def total(*names: str) -> int:
        return sum(model.get(name, 0) for model in spent.values() for name in names)

    return {"inputTokens": total("inputTokens"), "outputTokens": total("outputTokens"),
            "cacheTokens": total("cacheReadInputTokens", "cacheCreationInputTokens"), "cost": cost}
