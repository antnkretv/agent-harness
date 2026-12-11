from __future__ import annotations

import os

from agent_hook import Agent


class ClaudeCode(Agent):
    def notice(self, text: str) -> dict | None:
        return {"systemMessage": text}

    def start_env(self) -> dict[str, str]:
        return {"AGENT_REMOTE": os.environ.get("CLAUDE_CODE_REMOTE") or "false",
                "AGENT_ENV_FILE": os.environ.get("CLAUDE_ENV_FILE", "")}
