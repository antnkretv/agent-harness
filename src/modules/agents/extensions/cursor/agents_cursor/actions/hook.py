"""agents.parse-hook and agents.render-hook: hooks of Cursor in the common form and back."""

import json
from typing import Any, cast

from core.api import ActionResult
from engine.api.types import HookCall, HookIn, HookReply, RenderHookIn

from ..messages import msg

_EDITS = {"Write", "Delete"}
_CONTEXT = 10_000
"""Characters of a context Cursor takes, a longer one it drops."""


def parse_hook(i: HookCall) -> ActionResult[HookIn]:
    return {"status": "success", "data": cast(HookIn, _event(i["event"], i["payload"]) | {"agent": i["agent"]})}


# Пустой ответ оставляет решение самому агенту: явное разрешение отменило бы его вопрос человеку.
def render_hook(i: RenderHookIn) -> ActionResult[HookReply]:
    event, decision = i["call"]["event"], i["decision"]
    reply: dict[str, Any] | None = None
    if decision["decision"] == "context":
        reply = {"additional_context": _fitting(decision["context"])}
    elif decision["decision"] == "continue":
        reply = {"followup_message": decision["message"]}
    elif decision["decision"] == "deny" and event == "beforeSubmitPrompt":
        reply = {"continue": False, "user_message": decision["reason"]}
    elif decision["decision"] == "deny":
        reply = {"permission": "deny", "user_message": decision["reason"], "agent_message": decision["reason"]}
    return {"status": "success", "data": {"stdout": json.dumps(reply, ensure_ascii=False) if reply else "", "exitCode": 0}}


# Признака, что сообщение не от человека, Cursor не дает.
def _event(event: str, given: dict[str, Any]) -> dict[str, Any]:
    """Returns the common event without its agent."""
    found = {"session": given.get("parent_conversation_id") or given["conversation_id"]}
    match event:
        case "sessionStart":
            return {**found, "event": "session.start"}
        case "stop":
            return {**found, "event": "stop"}
        case "subagentStart":
            return {**found, "event": "subagent.start", "subagent": given["subagent_id"]}
        case "subagentStop":
            return {**found, "event": "subagent.stop", "subagent": given["subagent_id"]}
        case "beforeSubmitPrompt":
            return {**found, "event": "prompt.submit", "prompt": given["prompt"], "human": True}
    if "agent_id" in given:
        found["subagent"] = given["agent_id"]
    if event == "beforeReadFile":
        return {**found, "event": "file.read", "path": given["file_path"]}
    name, taken = given["tool_name"], given["tool_input"]
    if name in _EDITS:
        name, taken = "edit", {**taken, "path": taken["file_path"]}
    done = {**found, "event": "tool.before" if event == "preToolUse" else "tool.after", "tool": name, "input": taken}
    if name == "Shell" and event == "postToolUse":
        result = json.loads(given["tool_output"])
        done |= {"output": result["output"], "exitCode": result["exitCode"]}
    elif name == "Shell" and event == "postToolUseFailure":   # вывод вместо кода выхода
        done["output"] = given["error_message"]
    return done


def _fitting(text: str) -> str:
    """Returns a context Cursor takes."""
    if len(text) <= _CONTEXT:
        return text
    told = f"\n\n{msg('cursor_context_cut')}"
    return text[:_CONTEXT - len(told)] + told
