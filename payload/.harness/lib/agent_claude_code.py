from __future__ import annotations

import json
import os

from agent_hook import Agent
from executables import executable


class ClaudeCode(Agent):
    env = ("CLAUDE_CONFIG_DIR",)

    def notice(self, text: str) -> dict | None:
        return {"systemMessage": text}

    def start_env(self) -> dict[str, str]:
        return {"AGENT_REMOTE": os.environ.get("CLAUDE_CODE_REMOTE") or "false",
                "AGENT_ENV_FILE": os.environ.get("CLAUDE_ENV_FILE", "")}

    def link(self) -> str:
        remote = os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID", "")
        return "https://claude.ai/code/session_" + remote.removeprefix("cse_") if remote.startswith("cse_") else ""

    def command(self, session) -> list[str]:
        from agent_provider import SCHEMA, deny_hook, write_private

        args, env = session.args, session.env
        command = [executable("claude", path=env.get("PATH")), "-p", "--output-format", "stream-json", "--verbose", "--model", args.model,
                   "--permission-mode", "dontAsk", "--no-session-persistence", "--strict-mcp-config"]
        if args.effort:
            command += ["--effort", args.effort]
        if args.allowed_tools:
            command += ["--allowedTools", args.allowed_tools]
        disallowed = ",".join(filter(None, [args.disallowed_tools, "Bash" if args.mode == "reply" else ""]))
        if disallowed:
            command += ["--disallowedTools", disallowed]
        for folder in args.add_dir:
            command += ["--add-dir", folder]
        if session.readonly:
            command += ["--setting-sources", "user"]
        settings = session.temp / "settings.json"
        write_private(settings, {"hooks": {"PreToolUse": [
            {"matcher": "*", "hooks": [{"type": "command", "command": deny_hook(session, self.provider["hook"])}]}]}})
        command += ["--settings", str(settings)]
        if session.review:
            command += ["--json-schema", json.dumps(json.loads(SCHEMA.read_text(encoding="utf-8")), separators=(",", ":"))]
        return command
