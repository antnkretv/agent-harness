from __future__ import annotations

from agent_hook import Agent


def denied(text: str) -> dict:
    return {"permission": "deny", "user_message": text, "agent_message": text}


class Cursor(Agent):
    def reply(self, event: str, text: str) -> dict | None:
        if event == "read":
            return {"permission": "allow"}
        if event == "tool":
            return denied(text) if text else {"permission": "allow"}
        if event == "prompt":
            return {"continue": True}
        return {"followup_message": text} if text else {}

    def refuse(self, event: str, text: str) -> tuple[dict | None, int]:
        return {"continue": False, "user_message": text} if event == "prompt" else denied(text), 0
